// speechpad-format: turns a dictated text into a formatted one with a small language model.
//
// SpeechPad starts it with pipes and speaks JSON lines with it. There is no network. When the pipe closes, the process
// ends, so it can never stay behind. Built from the sources of llama.cpp, see CMakeLists.txt.
#include "ggml-backend.h"
#include "guide.h"
#include "llama.h"
#include "nlohmann/json.hpp"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <cstring>
#include <deque>
#include <filesystem>
#include <iostream>
#include <map>
#include <memory>
#include <mutex>
#include <thread>

#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#include <windows.h>
#endif

using json = nlohmann::json;
using Clock = std::chrono::steady_clock;

static std::mutex g_mutex;
static std::condition_variable g_wake;
static std::deque<json> g_requests;
static std::atomic<long long> g_cancelled{-1};  // Requests up to this number are not wanted any more.
static std::atomic<long long> g_current{-1};

static void say(const json & line) {
    std::string text = line.dump(-1, ' ', false, json::error_handler_t::replace) + "\n";
    fwrite(text.data(), 1, text.size(), stdout);
    fflush(stdout);
}

static double since(Clock::time_point t) { return std::chrono::duration<double>(Clock::now() - t).count(); }

static bool cancelled(void *) { return g_cancelled >= g_current; }

static void listen() {
    std::string line;
    while (std::getline(std::cin, line)) {
        json request = json::parse(line, nullptr, false);
        if (!request.is_object()) continue;
        if (request.contains("cancel")) {
            g_cancelled = request.value("cancel", -1LL);
            continue;
        }
        std::lock_guard<std::mutex> lock(g_mutex);
        g_requests.push_back(std::move(request));
        g_wake.notify_one();
    }
    fflush(stdout);
    std::_Exit(0);  // SpeechPad is gone or does not need this process any more, whatever it is doing.
}

static json devices() {
    json list = json::array();
    for (size_t i = 0; i < ggml_backend_dev_count(); i++) {
        ggml_backend_dev_props props;
        ggml_backend_dev_get_props(ggml_backend_dev_get(i), &props);
        const char * kind = props.type == GGML_BACKEND_DEVICE_TYPE_GPU    ? "gpu"
                            : props.type == GGML_BACKEND_DEVICE_TYPE_IGPU ? "igpu"
                            : props.type == GGML_BACKEND_DEVICE_TYPE_CPU  ? "cpu"
                                                                          : "other";
        list.push_back({{"id", props.name ? props.name : ""},
                        {"name", props.description ? props.description : ""},
                        {"kind", kind},
                        {"free", props.memory_free},
                        {"total", props.memory_total}});
    }
    return list;
}

struct Problem {
    std::string what;
};

class Writer {
  public:
    Writer(const std::string & path, const std::string & device, int threads, int context) {
        auto started = Clock::now();
        llama_model_params mp = llama_model_default_params();
        ggml_backend_dev_t chosen[2] = {nullptr, nullptr};
        mp.devices = chosen;
        mp.n_gpu_layers = 0;
        // The weights stay in the mapped file, which Windows can put aside at any time. A second copy, arranged for the
        // processor, is not faster for one text but takes up to 1.3 GB of our own memory.
        mp.use_extra_bufts = false;
        if (device != "cpu") {
            chosen[0] = ggml_backend_dev_by_name(device.c_str());
            if (!chosen[0]) throw Problem{"device"};
            mp.n_gpu_layers = 999;
            mp.split_mode = LLAMA_SPLIT_MODE_NONE;
        }
        model = llama_model_load_from_file(path.c_str(), mp);
        if (!model) throw Problem{"model"};
        vocab = llama_model_get_vocab(model);
        llama_context_params cp = llama_context_default_params();
        cp.n_ctx = context;
        cp.n_batch = cp.n_ubatch = 512;
        cp.n_seq_max = 2;  // The second one remembers the place where a guess began.
        cp.kv_unified = true;
        cp.n_outputs_max = OUTPUTS;  // Scores for every place of a batch would take half a gigabyte.
        cp.n_threads = cp.n_threads_batch = threads;
        cp.abort_callback = cancelled;
        cp.no_perf = true;
        cp.offload_kqv = cp.op_offload = device != "cpu";
        ctx = llama_init_from_model(model, cp);
        if (!ctx) throw Problem{"memory"};
        batch = llama_batch_ext_init(ctx);
        pieces.resize(llama_vocab_n_tokens(vocab));
        for (llama_token t = 0; t < (llama_token) pieces.size(); t++) {
            char buffer[256];
            int n = llama_token_to_piece(vocab, t, buffer, sizeof buffer, 0, false);
            if (n > 0) pieces[t].assign(buffer, n);
        }
        load_seconds = since(started);
    }

    ~Writer() {
        if (batch) llama_batch_ext_free(batch);
        if (ctx) llama_free(ctx);
        if (model) llama_model_free(model);
    }

    static constexpr uint32_t OUTPUTS = 48;
    double load_seconds = 0;

    json answer(const json & request) {
        auto started = Clock::now();
        Guide guide;
        bool guided = request.contains("rules");
        if (guided) guide.rules = rules(request["rules"]);
        // The text of the person never becomes a control token, whatever is in it.
        std::vector<llama_token> fixed = tokens(request.at("before").get<std::string>(), true);
        if (request.value("warm", false)) {  // Only the instruction, before the person has finished speaking.
            if (fixed.size() >= llama_n_ctx(ctx)) throw Problem{"long"};
            begin(fixed);
            return {{"seconds", since(started)}};
        }
        std::vector<llama_token> rest = tokens(request.at("text").get<std::string>(), false);
        std::vector<llama_token> after = tokens(request.at("after").get<std::string>(), true);
        rest.insert(rest.end(), after.begin(), after.end());
        float skip = request.value("skip", 0.0f);
        size_t limit = request.value("max_tokens", 1024);
        double seconds = request.value("seconds", 600.0);
        if (fixed.size() + rest.size() + limit > llama_n_ctx(ctx)) throw Problem{"long"};
        begin(fixed);
        process(rest);
        double prompt_seconds = since(started);

        State state;
        std::string text;
        size_t made = 0, chosen = 0, guessed = 0, wrong = 0;
        size_t ahead = request.value("guess", 0);  // So many words are computed at once.
        bool ended = false;
        while (made < limit) {
            if (cancelled(nullptr)) throw Problem{"cancelled"};
            if (since(started) > seconds) throw Problem{"time"};
            llama_token token = guided ? pick(guide, state, skip, scores()) : greedy();
            chosen++;
            if (token == LLAMA_TOKEN_NULL) throw Problem{"stuck"};
            if (llama_vocab_is_eog(vocab, token)) { ended = true; break; }
            std::string added = pieces[token];
            if (guided) {
                guide.feed(state, pieces[token]);
                std::string forced = guide.rest(state);
                if (!forced.empty() && guide.feed(state, forced)) added += forced;
                if (guide.rules.keep && guide.done(state) && state.place != State::WORD) { text += added; ended = true; break; }
            }
            text += added;
            std::vector<llama_token> next = added == pieces[token] ? std::vector<llama_token>{token} : tokens(added, false);
            std::string guess = ahead && guide.rules.keep && !state.in_title ? guide.ahead(state, ahead) : "";
            if (guess.empty()) {
                made += next.size();
                process(next);
                continue;
            }
            // The words are known, only the marks between them are not. So the rest of the sentence is computed in one go
            // as the person punctuated it, and the model says at every place whether it agrees.
            std::vector<llama_token> more = tokens(guess, false);
            guessed++;
            size_t agreed = check(guide, state, next, more, text);
            made += next.size() + agreed;
            chosen += agreed;
            wrong += agreed < more.size();
        }
        if (!ended) throw Problem{"limit"};
        return {{"text", text}, {"tokens", made}, {"steps", chosen}, {"guesses", guessed}, {"wrong", wrong}, {"prompt_seconds", prompt_seconds}, {"seconds", since(started)}};
    }

  private:
    llama_model * model = nullptr;
    llama_context * ctx = nullptr;
    const llama_vocab * vocab = nullptr;
    llama_batch_ext * batch = nullptr;
    llama_pos position = 0;
    std::vector<std::string> pieces;
    std::map<std::vector<llama_token>, std::vector<uint8_t>> saved;  // The state after an instruction.
    std::vector<std::pair<float, llama_token>> order;

    static Rules rules(const json & r) {
        Rules out;
        out.keep = r.value("keep", true);
        for (const auto & w : r.value("words", json::array())) out.words.push_back(decode(w.get<std::string>()));
        out.prepare();
        auto mark = [&](const char * name, std::vector<char> & flags) {
            for (const auto & i : r.value(name, json::array()))
                if (i.get<size_t>() < flags.size()) flags[i.get<size_t>()] = 1;
        };
        mark("new_lines", out.new_line);
        mark("spare", out.spare);
        mark("stop", out.stop);
        mark("item", out.item);
        mark("colon", out.colon);
        mark("dash", out.dash);
        const json marks = r.value("marks", json::object());
        for (const auto & [i, m] : marks.items())
            if (std::stoul(i) < out.marks.size()) out.marks[std::stoul(i)] = decode(m.template get<std::string>());
        for (const Text & w : out.words) if (w.empty()) throw Problem{"request"};
        if (out.words.empty()) throw Problem{"request"};
        out.title = r.value("title", false);
        out.lists = r.value("lists", true);
        out.bold = r.value("bold", false);
        out.lines = r.value("lines", true);
        out.calls = r.value("calls", true);
        return out;
    }

    std::vector<llama_token> tokens(const std::string & text, bool special) {
        std::vector<llama_token> out(text.size() + 8);
        int n = llama_tokenize(vocab, text.data(), (int) text.size(), out.data(), (int) out.size(), false, special);
        if (n < 0) throw Problem{"tokens"};
        out.resize(n);
        return out;
    }

    void process(const std::vector<llama_token> & list) {
        process(list, [](size_t) { return false; });
    }

    // The scores are kept for the last token and where `wanted` says so.
    template <typename Wanted> std::vector<int32_t> process(const std::vector<llama_token> & list, Wanted wanted) {
        std::vector<int32_t> places;
        for (size_t i = 0; i < list.size();) {
            llama_batch_ext_clear(batch);
            size_t end = std::min(list.size(), i + 512);
            for (; i < end; i++) {
                int32_t place = llama_batch_ext_add_token(batch, 0, list[i]);
                llama_batch_ext_set_pos(batch, place, &position);
                if (i + 1 == list.size() || wanted(i)) llama_batch_ext_set_output_logits(batch, place, true);
                places.push_back(place);
                position++;
            }
            int code = llama_process(ctx, LLAMA_PROCESS_TYPE_DECODE, batch);
            if (cancelled(nullptr)) throw Problem{"cancelled"};
            if (code) throw Problem{"compute"};
        }
        return places;
    }

    // Compute `next` and then `more`, which is a guess. Return how many tokens of the guess the model would write too; what
    // comes after them is forgotten.
    size_t check(const Guide & guide, State & state, const std::vector<llama_token> & next,
                 const std::vector<llama_token> & more, std::string & text) {
        // Inside of a word nothing is chosen, so only the other places need the scores.
        std::vector<char> open;
        State s = state;
        size_t usable = 0;
        for (; usable < more.size(); usable++) {
            open.push_back(!(s.place == State::WORD && s.at));
            if (!guide.feed(s, pieces[more[usable]])) break;
        }
        open.resize(usable);
        llama_memory_t memory = llama_get_memory(ctx);
        llama_memory_seq_rm(memory, 1, -1, -1);
        llama_memory_seq_cp(memory, 0, 1, -1, -1);
        llama_pos before = position;
        std::vector<llama_token> all = next;
        all.insert(all.end(), more.begin(), more.begin() + usable);
        std::vector<int32_t> places = process(all, [&](size_t i) { return i + 1 >= next.size() && i + 1 - next.size() < usable && open[i + 1 - next.size()]; });
        size_t agreed = 0;
        std::string rest;
        for (size_t i = 0; i < usable; i++) rest += pieces[more[i]];
        size_t at = 0;
        for (; agreed < usable; agreed++) {
            if (open[agreed]) {
                llama_token token = pick(guide, state, 0, scores(places[next.size() - 1 + agreed]));
                if (token == LLAMA_TOKEN_NULL) throw Problem{"stuck"};
                // The same letters may be cut into other tokens.
                if (llama_vocab_is_eog(vocab, token) || rest.compare(at, pieces[token].size(), pieces[token]) != 0) break;
            }
            guide.feed(state, pieces[more[agreed]]);
            text += pieces[more[agreed]];
            at += pieces[more[agreed]].size();
        }
        if (agreed == usable) {
            llama_memory_seq_rm(memory, 1, -1, -1);
            return agreed;
        }
        llama_memory_seq_rm(memory, 0, -1, -1);
        llama_memory_seq_cp(memory, 1, 0, -1, -1);
        llama_memory_seq_rm(memory, 1, -1, -1);
        position = before;
        all.resize(next.size() + agreed);
        process(all);
        return agreed;
    }

    // Put the model right behind the instruction. It is read once and remembered.
    void begin(const std::vector<llama_token> & fixed) {
        llama_memory_clear(llama_get_memory(ctx), true);
        position = 0;
        auto found = saved.find(fixed);
        if (found != saved.end()) {
            if (llama_state_seq_set_data(ctx, found->second.data(), found->second.size(), 0)) {
                position = (llama_pos) fixed.size();
                return;
            }
            llama_memory_clear(llama_get_memory(ctx), true);
        }
        process(fixed);
        std::vector<uint8_t> state(llama_state_seq_get_size(ctx, 0));
        state.resize(llama_state_seq_get_data(ctx, state.data(), state.size(), 0));
        if (saved.size() >= 4) saved.clear();
        if (!state.empty()) saved[fixed] = std::move(state);
    }

    const float * scores(int32_t place = -1) {
        const float * logits = llama_get_logits_ith(ctx, place);
        if (!logits) throw Problem{"compute"};
        if (!(logits[0] == logits[0])) throw Problem{"broken"};  // Not a number: a broken driver.
        return logits;
    }

    llama_token greedy() {
        const float * logits = scores();
        return (llama_token) (std::max_element(logits, logits + pieces.size()) - logits);
    }

    // The most likely token that the rules allow.
    llama_token pick(const Guide & guide, const State & state, float skip, const float * logits) {
        llama_token top = (llama_token) (std::max_element(logits, logits + pieces.size()) - logits);
        State first = state;  // Most of the time the rules allow the best one, and nothing has to be sorted.
        if (skip <= 0 && !pieces[top].empty() && !llama_vocab_is_eog(vocab, top) && guide.feed(first, pieces[top])) return top;
        order.resize(pieces.size());
        for (size_t t = 0; t < pieces.size(); t++) order[t] = {logits[t], (llama_token) t};
        auto higher = [](const auto & a, const auto & b) { return a.first > b.first; };
        size_t sorted = 0;
        llama_token spare = LLAMA_TOKEN_NULL;  // The best one so far, but it begins a word that can be left out.
        float limit = 0;
        for (size_t part : {size_t(64), size_t(2048), order.size()}) {
            part = std::min(part, order.size());
            std::partial_sort(order.begin() + sorted, order.begin() + part, order.end(), higher);
            for (; sorted < part; sorted++) {
                llama_token t = order[sorted].second;
                if (spare != LLAMA_TOKEN_NULL && order[sorted].first < limit) return spare;
                if (llama_vocab_is_eog(vocab, t)) {
                    if (guide.done(state)) return t;
                    continue;
                }
                if (pieces[t].empty()) continue;
                State copy = state;
                if (!guide.feed(copy, pieces[t])) continue;
                if (skip <= 0 || !guide.at_spare(state, copy)) return t;
                if (spare == LLAMA_TOKEN_NULL) spare = t, limit = order[sorted].first - skip;
            }
        }
        return spare;
    }
};

static void quiet(ggml_log_level level, const char * text, void *) {
    if (level == GGML_LOG_LEVEL_ERROR) fputs(text, stderr);
}

static std::string folder() {
#ifdef _WIN32
    std::wstring wide(32768, 0);
    wide.resize(GetModuleFileNameW(nullptr, wide.data(), (DWORD) wide.size()));
    wide.resize(wide.find_last_of(L'\\'));
    std::string text(WideCharToMultiByte(CP_UTF8, 0, wide.data(), (int) wide.size(), nullptr, 0, nullptr, nullptr), 0);
    WideCharToMultiByte(CP_UTF8, 0, wide.data(), (int) wide.size(), text.data(), (int) text.size(), nullptr, nullptr);
    return text;
#else
    return std::filesystem::read_symlink("/proc/self/exe").parent_path().string();
#endif
}

static int run(int argc, char ** argv) {
    std::string model, device = "cpu";
    int threads = 4, context = 4096;
    bool list = false;
    for (int i = 1; i < argc; i++) {
        std::string name = argv[i];
        if (name == "--devices") { list = true; continue; }
        if (i + 1 >= argc) break;
        std::string value = argv[++i];
        if (name == "--model") model = value;
        if (name == "--device") device = value;
        if (name == "--threads") threads = std::max(1, std::atoi(value.c_str()));
        if (name == "--context") context = std::max(512, std::atoi(value.c_str()));
    }
    llama_log_set(quiet, nullptr);
    // Only from the folder of this program. The part for video cards has a name that is not found by itself, so the
    // processor mode does not even look at their drivers.
    std::string home = folder();
    ggml_backend_load_all_from_path(home.c_str());
    if (list || device != "cpu") {
#ifdef _WIN32
        ggml_backend_load((home + "\\format-vulkan.dll").c_str());
#else
        ggml_backend_load((home + "/format-vulkan.so").c_str());
#endif
    }
    if (list) {
        say({{"event", "devices"}, {"devices", devices()}});
        return 0;
    }
    std::thread(listen).detach();
    llama_backend_init();
    std::unique_ptr<Writer> writer;
    try {
        writer = std::make_unique<Writer>(model, device, threads, context);
    } catch (const Problem & problem) {
        say({{"event", "failed"}, {"why", problem.what}});
        return 1;
    } catch (const std::exception & error) {
        say({{"event", "failed"}, {"why", "model"}, {"detail", error.what()}});
        return 1;
    }
    say({{"event", "ready"}, {"device", device}, {"seconds", writer->load_seconds}});
    for (;;) {
        json request;
        {
            std::unique_lock<std::mutex> lock(g_mutex);
            g_wake.wait(lock, [] { return !g_requests.empty(); });
            request = std::move(g_requests.front());
            g_requests.pop_front();
        }
        long long id = request.value("id", 0LL);
        g_current = id;
        json reply;
        try {
            if (cancelled(nullptr)) throw Problem{"cancelled"};
            reply = writer->answer(request);
            reply["event"] = "done";
        } catch (const Problem & problem) {
            reply = {{"event", "error"}, {"why", problem.what}};
        } catch (const std::exception & error) {
            reply = {{"event", "error"}, {"why", "compute"}, {"detail", error.what()}};
        }
        reply["id"] = id;
        say(reply);
    }
}

#ifdef _WIN32
int wmain(int argc, wchar_t ** wide) {
    _setmode(_fileno(stdin), _O_BINARY);
    _setmode(_fileno(stdout), _O_BINARY);
    SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX | SEM_NOOPENFILEERRORBOX);
    std::vector<std::string> texts;
    for (int i = 0; i < argc; i++) {
        std::string text(WideCharToMultiByte(CP_UTF8, 0, wide[i], -1, nullptr, 0, nullptr, nullptr), 0);
        WideCharToMultiByte(CP_UTF8, 0, wide[i], -1, text.data(), (int) text.size(), nullptr, nullptr);
        text.resize(strlen(text.c_str()));
        texts.push_back(text);
    }
    std::vector<char *> args;
    for (auto & text : texts) args.push_back(text.data());
    return run(argc, args.data());
}
#else
int main(int argc, char ** argv) { return run(argc, argv); }
#endif
