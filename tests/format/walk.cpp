// Plays a model that knows nothing: it takes any letter the guide allows. What comes out has to pass the check of
// SpeechPad every time. Reads a dictation from stdin (see tests/test_smart.py) and prints JSON strings.
#include "../../formatter/guide.h"

#include <cstdio>
#include <iostream>
#include <random>
#include <set>

int main() {
    Guide guide;
    Rules & r = guide.rules;
    std::string line;
    auto number = [&] { std::getline(std::cin, line); return std::stoi(line); };
    unsigned seed = number();
    int walks = number();
    r.keep = number();
    r.title = number();
    r.lists = number();
    r.bold = number();
    r.lines = number();
    int count = number();
    std::set<char32_t> letters;
    for (char32_t c : Text(U" \n\n\n.,!?:;-*#\u2014abx")) letters.insert(c);
    for (int i = 0; i < count; i++) {
        std::getline(std::cin, line);
        r.words.push_back(decode(line));
        for (char32_t c : r.words.back()) { letters.insert(c); letters.insert(lower(c)); }
    }
    r.prepare();
    for (auto list : {&r.new_line, &r.spare, &r.stop, &r.item, &r.colon, &r.dash})
        for (int left = number(); left > 0; left--) (*list)[number()] = 1;
    std::mt19937 random(seed);
    for (int walk = 0; walk < walks; walk++) {
        State state;
        std::string text;
        bool ended = false;
        for (int steps = 0; steps < 20000 && !ended; steps++) {
            if (guide.done(state) && (r.keep || random() % 3 == 0)) { ended = true; break; }
            std::vector<char32_t> open;
            for (char32_t c : letters) {
                State next = state;
                if (guide.feed(next, encode(Text(1, c)))) open.push_back(c);
            }
            if (open.empty()) { ended = guide.done(state); break; }
            std::string piece = encode(Text(1, open[random() % open.size()]));
            guide.feed(state, piece);
            text += piece;
            std::string forced = guide.rest(state);
            if (!forced.empty()) {
                if (!guide.feed(state, forced)) { printf("REFUSED %s\n", forced.c_str()); return 1; }
                text += forced;
            }
        }
        std::string shown;
        for (char c : text) shown += c == '\n' ? std::string("\\n") : std::string(1, c);
        printf("%s %s\n", ended ? "DONE" : "STUCK", shown.c_str());
    }
}
