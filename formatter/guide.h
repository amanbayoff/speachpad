// Keeps the answer of the language model inside what a formatted dictation may be.
//
// The model only chooses between allowed characters. In the mode "keep" the words of the dictation must come out one
// after another, so the model decides about punctuation, capitals, paragraphs, lists and a title, and cannot change,
// lose or add a word. In the mode "rewrite" it may leave out the words that are marked as spare. Only the title is written
// freely: SpeechPad checks it afterwards and throws it away when it says something new.
#pragma once

#include <cstdint>
#include <string>
#include <vector>

using Text = std::u32string;

inline char32_t lower(char32_t c) {
    if (c < 0x80) return c >= 'A' && c <= 'Z' ? c + 32 : c;
    if (c >= 0xC0 && c <= 0xDE && c != 0xD7) return c + 32;
    if (c >= 0x100 && c <= 0x17F) {
        if (c == 0x130) return 'i';
        if (c == 0x178) return 0xFF;
        if ((c >= 0x139 && c <= 0x148) || (c >= 0x179 && c <= 0x17E)) return c % 2 ? c + 1 : c;
        return c % 2 || c == 0x138 || c == 0x17F ? c : c + 1;
    }
    if (c == 0x18F) return 0x259;
    if (c == 0x218 || c == 0x21A) return c + 1;
    if (c >= 0x400 && c <= 0x40F) return c + 80;
    if (c >= 0x410 && c <= 0x42F) return c + 32;
    if (c == 0x4C0) return 0x4CF;
    if (c >= 0x4C1 && c <= 0x4CE) return c % 2 ? c + 1 : c;
    if ((c >= 0x460 && c <= 0x481) || (c >= 0x48A && c <= 0x4BF) || (c >= 0x4D0 && c <= 0x52F)) return c % 2 ? c : c + 1;
    if (c >= 0x531 && c <= 0x556) return c + 48;
    return c;
}

inline bool apostrophe(char32_t c) {
    return c == '\'' || c == '`' || c == 0xB4 || c == 0x2BB || c == 0x2BC || c == 0x2018 || c == 0x2019;
}

inline char32_t fold(char32_t c) { return apostrophe(c) ? U'\'' : lower(c); }

inline Text fold(const Text & text) {
    Text out;
    for (char32_t c : text) out += fold(c);
    return out;
}

inline Text decode(const std::string & bytes) {  // Damaged bytes become U+FFFD, which no rule allows.
    Text out;
    for (size_t i = 0; i < bytes.size();) {
        unsigned char b = bytes[i];
        int n = b < 0x80 ? 1 : b >> 5 == 6 ? 2 : b >> 4 == 14 ? 3 : b >> 3 == 30 ? 4 : 0;
        if (!n || i + n > bytes.size()) { out += U'\uFFFD'; i++; continue; }
        char32_t c = n == 1 ? b : b & (0xFF >> (n + 1));
        for (int k = 1; k < n; k++) c = c << 6 | (static_cast<unsigned char>(bytes[i + k]) & 0x3F);
        out += c;
        i += n;
    }
    return out;
}

inline std::string encode(const Text & text) {
    std::string out;
    for (char32_t c : text) {
        if (c < 0x80) out += char(c);
        else if (c < 0x800) { out += char(0xC0 | c >> 6); out += char(0x80 | (c & 63)); }
        else if (c < 0x10000) { out += char(0xE0 | c >> 12); out += char(0x80 | (c >> 6 & 63)); out += char(0x80 | (c & 63)); }
        else { out += char(0xF0 | c >> 18); out += char(0x80 | (c >> 12 & 63)); out += char(0x80 | (c >> 6 & 63)); out += char(0x80 | (c & 63)); }
    }
    return out;
}

struct Rules {
    bool keep = true;
    std::vector<Text> words;          // The dictation as it was written.
    std::vector<Text> folded;         // The same for comparing, see prepare().
    std::vector<char> new_line;       // The person said "new line" before this word.
    std::vector<char> spare;          // rewrite: may be left out.
    // Where a sentence, an item of a list and a line before a list may end: before these words. The person's own
    // punctuation says that, so the model cannot tear a sentence apart. Without it every place is open.
    std::vector<char> stop, item, colon, dash;
    std::vector<Text> marks;          // keep: the person's own punctuation before these words.
    bool title = false, lists = true, bold = false, lines = true, calls = true;
    size_t max_title = 7, max_title_letters = 60, max_bold = 6;

    void prepare() {
        folded.clear();
        for (const Text & w : words) folded.push_back(fold(w));
        new_line.resize(words.size());
        spare.resize(words.size());
        stop.resize(words.size());
        item.resize(words.size());
        colon.resize(words.size());
        dash.resize(words.size());
        marks.resize(words.size());
    }
};

struct State {
    enum Place { LINE, HASH, TITLE, WORD, MARK, SPACE, JOINED, STAR, CLOSING_STAR, BOLD_END, DASH, BREAK } place = LINE;
    size_t next = 0, at = 0;          // The word that comes next; keep: its letter that comes next.
    Text word;                        // "rewrite": the letters of the current word.
    size_t letters = 0;               // Of the title.
    size_t words = 0;                 // In this line.
    size_t total = 0;                 // In the whole answer, without the title.
    int breaks = 0;
    bool in_title = false, in_item = false, in_bold = false, had_title = false;
    bool after_colon = false, after_item = false;
    char32_t mark = 0;                // The punctuation after the last word.
    bool line_bold = false;
    std::string part;                 // The first bytes of a letter whose other bytes are in the next token.
};

class Guide {
  public:
    Rules rules;

    bool done(const State & s) const {
        if (!s.part.empty() || s.in_bold || s.in_title || s.total == 0) return false;
        if (s.place != State::WORD && s.place != State::MARK && s.place != State::BOLD_END) return false;
        if (s.place == State::WORD && !complete(s)) return false;
        return next(s) == rules.words.size() || (!rules.keep && skippable(next(s), rules.words.size()));
    }

    // Whether these bytes may follow; `s` is changed only when they may.
    bool feed(State & s, const std::string & bytes) const {
        State t = s;
        std::string all = t.part + bytes;
        t.part.clear();
        size_t i = 0;
        while (i < all.size()) {
            unsigned char b = all[i];
            size_t n = b < 0x80 ? 1 : b >> 5 == 6 ? 2 : b >> 4 == 14 ? 3 : b >> 3 == 30 ? 4 : 0;
            if (!n) return false;
            if (i + n > all.size()) {
                t.part = all.substr(i);
                if (!may_begin(t, t.part)) return false;
                break;
            }
            Text c = decode(all.substr(i, n));
            if (!step(t, c[0])) return false;
            i += n;
        }
        s = t;
        return true;
    }

    // The letters that must follow until the end of the word. Nothing is left to choose there.
    std::string rest(const State & s) const {
        if (s.in_title || s.place != State::WORD || !s.part.empty()) return "";
        if (rules.keep) return s.at ? encode(rules.words[s.next].substr(s.at)) : "";
        size_t found = NONE;
        for (size_t i = s.next; i < rules.words.size() && skippable(s.next, i); i++) {
            if (!begins(i, s.word)) continue;
            if (found != NONE && rules.folded[found] != rules.folded[i]) return "";
            if (found == NONE) found = i;
        }
        return found == NONE ? "" : encode(rules.words[found].substr(s.word.size()));
    }

    // keep: how the text goes on when the model changes nothing, until the end of the sentence.
    std::string ahead(const State & s, size_t count) const {
        if (s.at || !s.part.empty() || s.next >= rules.words.size()) return "";
        bool item = s.place == State::BREAK && s.breaks == 1 && rules.lists && (s.after_colon || s.after_item);
        bool line = s.place == State::BREAK && s.breaks == 2;
        if (s.place != State::WORD && s.place != State::MARK && s.place != State::SPACE && s.place != State::JOINED &&
            s.place != State::DASH && !item && !line) return "";
        if (s.place == State::MARK && s.mark != ',') return "";  // A new line may follow.
        Text out = item ? U"- " : s.place == State::DASH ? U" " : U"";
        for (size_t i = s.next; i < rules.words.size() && i < s.next + count; i++) {
            bool begun = i == s.next && s.place != State::WORD;  // The mark or the space is there already.
            const Text & mark = rules.marks[i];
            if (!begun && !mark.empty() && mark != U",") break;
            if (rules.new_line[i]) break;
            if (!begun) out += mark;
            if (i > s.next || s.place == State::WORD || s.place == State::MARK) out += U' ';
            Text word = rules.words[i];
            out += word;
        }
        return encode(out);
    }

    // Whether the next letter would begin a word that may be left out.
    bool at_spare(const State & before, const State & after) const {
        if (rules.keep || after.in_title || after.total == before.total || !after.part.empty()) return false;
        size_t i = match(after, after.word, false);
        return i == before.next && i != NONE && rules.spare[i];
    }

  private:
    static bool digit(char32_t c) { return c >= '0' && c <= '9'; }

    static bool letter(char32_t c) {
        return digit(c) || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || apostrophe(c) ||
               (c >= 0xC0 && c <= 0x24F && c != 0xD7 && c != 0xF7) || (c >= 0x250 && c <= 0x2AF) ||
               (c >= 0x400 && c <= 0x52F) || (c >= 0x531 && c <= 0x587) || (c >= 0x10A0 && c <= 0x10FF);
    }

    static constexpr size_t NONE = SIZE_MAX;

    bool begins(size_t index, const Text & w) const { return rules.folded[index].compare(0, w.size(), w) == 0; }

    bool skippable(size_t from, size_t to) const {
        for (size_t i = from; i < to; i++) if (!rules.spare[i] || rules.new_line[i]) return false;
        return true;
    }

    // rewrite: which dictated word these letters are. The nearest one, so nothing is left out without need.
    size_t match(const State & s, const Text & w, bool whole) const {
        for (size_t i = s.next; i < rules.words.size() && skippable(s.next, i); i++)
            if (begins(i, w) && (!whole || rules.folded[i].size() == w.size())) return i;
        return NONE;
    }

    // The place behind the word that is being written.
    size_t next(const State & s) const {
        if (rules.keep || s.place != State::WORD) return s.next;
        size_t i = match(s, s.word, true);
        return i == NONE ? s.next : i + 1;
    }

    bool complete(const State & s) const { return rules.keep ? s.at == 0 : match(s, s.word, true) != NONE; }

    bool may_begin(const State & s, const std::string & part) const {
        // Some bytes of the letter are still missing: only the beginning of a letter that fits here.
        unsigned char b = part[0];
        for (int k = 0; k < 64 && part.size() == 1 && b < 0xE0; k++) {
            State t = s;
            if (step(t, decode(part + char(0x80 | k))[0])) return true;
        }
        if (b < 0xE0) return false;
        Text rare = U"\u2014\u2026\u2019";
        for (const Text & w : rules.words) for (char32_t c : w) if (c >= 0x800) rare += c;
        for (char32_t c : rare) {
            State t = s;
            if (encode(Text(1, c)).compare(0, part.size(), part) == 0 && step(t, c)) return true;
        }
        return false;
    }

    // Whether bold words can end with a colon soon enough.
    bool can_close(size_t next, size_t words) const {
        for (; words < rules.max_bold && next + 1 < rules.words.size(); words++, next++)
            if (rules.colon[next + 1]) return true;
        return false;
    }

    bool begin_word(State & s, char32_t c) const {
        if (s.in_bold && !can_close(s.next, s.words)) return false;
        if (rules.keep) {
            if (s.next >= rules.words.size() || fold(c) != rules.folded[s.next][0]) return false;
            s.at = 1;
            s.mark = 0;
            if (s.at == rules.words[s.next].size()) end_kept(s);
        } else {
            s.word = Text(1, fold(c));
            s.mark = 0;
            size_t i = match(s, s.word, false);
            if (i == NONE || (s.in_bold && !can_close(i, s.words))) return false;
        }
        s.words++;
        s.total++;
        s.place = State::WORD;
        return true;
    }

    bool title(State & s, char32_t c) const {
        if (c == '\n') {
            if (!s.letters) return false;
            s.in_title = false;
            s.had_title = true;
            s.words = 0;
            s.breaks = 1;
            s.place = State::BREAK;
            return true;
        }
        if (c == ' ') return ++s.words < rules.max_title;
        return (letter(c) || c == '-' || c == ',') && ++s.letters <= rules.max_title_letters;
    }

    void end_kept(State & s) const {
        char32_t last = rules.words[s.next].back();
        if (last == '.' || last == '!' || last == '?') s.mark = last;  // "etc." may end a sentence as it is.
        s.next++;
        s.at = 0;
    }

    bool must_break(const State & s) const {
        return s.next < rules.new_line.size() && s.next > 0 && rules.new_line[s.next];
    }

    // Whether the line may end here with a colon and a list may follow.
    bool before_list(const State & s) const {
        return rules.lines && rules.lists && s.next < rules.words.size() && rules.colon[s.next];
    }

    bool end_line(State & s) const {
        bool sentence = s.mark == '.' || s.mark == '!' || s.mark == '?' || s.mark == ':' || s.mark == 0x2026;
        if (s.in_bold || s.next >= rules.words.size()) return false;
        if (s.line_bold && s.mark != ':') return false;  // Bold words are the beginning of a list.
        if (!rules.lines && !must_break(s)) return false;
        if (!s.in_item && !sentence && !must_break(s)) return false;
        if (s.in_item && !rules.item[s.next] && !rules.stop[s.next]) return false;
        s.after_colon = s.mark == ':';
        s.after_item = s.in_item;
        s.in_item = s.line_bold = false;
        s.words = 0;
        s.mark = 0;
        s.breaks = 1;
        s.place = State::BREAK;
        return true;
    }

    // The place after a finished word, with or without punctuation.
    bool after_word(State & s, char32_t c) const {
        if (c == ' ') {
            if (must_break(s) || s.next >= rules.words.size()) return false;
            if (s.line_bold && !s.in_bold) return false;  // The bold words are a line of their own.
            if (s.in_bold && (s.mark || !can_close(s.next, s.words))) return false;
            s.place = State::SPACE;
            return true;
        }
        if (c == '\n') return end_line(s);
        if (c == '*' && s.in_bold && (s.mark == ':' || before_list(s))) { s.place = State::CLOSING_STAR; return true; }
        if (s.place == State::BOLD_END) {
            if (c != ':' || s.mark) return false;
            s.mark = c;
            return true;
        }
        if (c == '-' && s.place == State::WORD && rules.keep && s.next < rules.words.size() && !must_break(s) &&
            !digit(rules.words[s.next][0])) {
            s.place = State::JOINED;
            return true;
        }
        if (c == '.' || c == ',' || c == '!' || c == '?' || c == ':' || c == ';' || c == 0x2026) {
            if (s.place != State::WORD || s.mark) return false;
            if (c == '!' && !rules.calls) return false;
            if (c == ':' && s.in_item) return false;
            if (c == ':' && !before_list(s)) return false;
            if (s.in_bold && c != ':') return false;
            bool end = s.next >= rules.words.size();
            if (!end && (c == '.' || c == '!' || c == '?' || c == 0x2026) && !rules.stop[s.next] && !rules.new_line[s.next] &&
                !(s.in_item && rules.item[s.next])) return false;
            s.mark = c;
            s.place = State::MARK;
            return true;
        }
        return false;
    }

    bool step(State & s, char32_t c) const {
        switch (s.place) {
        case State::BREAK:
            if (c == '\n') return ++s.breaks <= 2;
            s.place = State::LINE;
            [[fallthrough]];
        case State::LINE: {
            bool first = !s.total;
            if (rules.title && !s.had_title && c != '#') return false;  // SpeechPad knows whether it wants one.
            if (!rules.title && c == '#') return false;
            if (c == '#') {
                if (s.had_title || !first) return false;
                s.in_title = true;
                s.place = State::HASH;
                return true;
            }
            if (c == '-') {
                if (!rules.lists || !(s.after_colon || (s.after_item && s.breaks == 1))) return false;
                s.in_item = true;
                s.place = State::DASH;
                return true;
            }
            if (s.after_colon && rules.lists && !must_break(s)) return false;  // Nothing but a list follows.
            if (!first && s.breaks == 1 && !must_break(s)) return false;  // Paragraphs have an empty line between.
            if (c == '*') { 
                if (!rules.bold) return false;
                if (!can_close(s.next, 0)) return false;
                s.place = State::STAR;
                return true;
            }
            return begin_word(s, c);
        }
        case State::HASH:
        case State::DASH:
            if (c != ' ') return false;
            s.place = s.in_title ? State::TITLE : State::SPACE;
            return true;
        case State::TITLE:
            return title(s, c);
        case State::STAR:
            if (c != '*') return false;
            s.in_bold = s.line_bold = true;
            s.place = State::JOINED;
            return true;
        case State::CLOSING_STAR:
            if (c != '*') return false;
            s.in_bold = false;
            s.place = State::BOLD_END;
            return true;
        case State::JOINED:  // A letter must follow at once: after "**" and after a hyphen.
            return begin_word(s, c);
        case State::SPACE:
            if ((c == 0x2014 || c == 0x2013) && s.words && !s.in_bold && !s.mark &&
                s.next < rules.words.size() && rules.dash[s.next]) {
                s.place = State::HASH;  // The dash wants a space, and there is no second one after it.
                s.mark = ';';
                return true;
            }
            return begin_word(s, c);
        case State::WORD:
            if (!rules.keep) {
                Text longer = s.word + fold(c);
                size_t i = c > ' ' ? match(s, longer, false) : NONE;
                if (i != NONE) {  // Inside of a word only the capitals the person dictated, like "Wi-Fi".
                    if (c != fold(c) && !apostrophe(c) && c != rules.words[i][s.word.size()]) return false;
                    s.word = longer;
                    return true;
                }
                if (!complete(s)) return false;
                State t = s;
                t.next = next(s);
                if (t.next == 0) return false;
                char32_t last = rules.words[t.next - 1].back();
                if (last == '.' || last == '!' || last == '?') t.mark = last;
                if (!after_word(t, c)) return false;
                s = t;
                return true;
            }
            if (s.at == 0) return after_word(s, c);
            if (fold(c) != rules.folded[s.next][s.at]) return false;
            if (c != rules.words[s.next][s.at] && !apostrophe(c)) return false;  // Capitals only at the beginning.
            if (++s.at == rules.words[s.next].size()) end_kept(s);
            return true;
        case State::MARK:
        case State::BOLD_END:
            return after_word(s, c);
        }
        return false;
    }
};
