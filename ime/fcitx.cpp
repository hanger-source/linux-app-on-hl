// Fcitx owns toolkit input contexts. The host owns composition and candidates.
#include "wire.h"
#include <fcitx/addonfactory.h>
#include <fcitx/addoninstance.h>
#include <fcitx/addonmanager.h>
#include <fcitx/inputcontext.h>
#include <fcitx/inputpanel.h>
#include <fcitx/instance.h>
#include <fcitx-utils/event.h>
#include <fcitx-utils/utf8.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>
#include <cerrno>
#include <cstring>
#include <stdexcept>

namespace {
using namespace fcitx;

class MacInput final : public AddonInstance {
    int listener = -1, peer = -1;
    std::unique_ptr<EventSourceIO> acceptSource, channel;
    std::vector<std::unique_ptr<HandlerTableEntry<EventHandler>>> watchers;
    InputContext *focus = nullptr;
    uint32_t generation = 1;
    bool connected = false, enabled = false, marked = false;
    bool announcedFocus = false;
    std::string incoming, outgoing;

    static bool eligible(InputContext *ic) {
        return ic && ic->hasFocus() &&
               !ic->capabilityFlags().testAny(CapabilityFlag::PasswordOrSensitive) &&
               !ic->capabilityFlags().test(CapabilityFlag::Disable);
    }

    void clearMark() {
        if (!marked) return;
        marked = false;
        focus->inputPanel().setClientPreedit(Text());
        focus->updatePreedit();
    }

    void disconnect() {
        if (peer < 0) return;
        channel->setEnabled(false);
        close(peer);
        peer = -1;
        clearMark();
        fprintf(stderr, "LAOH input disconnected\n");
    }

    void flush() {
        while (!outgoing.empty()) {
            auto n = send(peer, outgoing.data(), outgoing.size(), MSG_NOSIGNAL);
            if (n < 0 && errno == EINTR) continue;
            if (n < 0 && errno == EAGAIN) {
                channel->setEvents(IOEventFlags(IOEventFlag::In) | IOEventFlag::Out);
                return;
            }
            if (n <= 0) return disconnect();
            outgoing.erase(0, n);
        }
        channel->setEvents(IOEventFlag::In);
    }

    void notify() {
        if (peer < 0) return;
        LAOHFocus state{LAOH_IME_VERSION, generation, 0, 0, 0, 0, 0};
        if (enabled) {
            const auto &r = focus->cursorRect();
            state.flags = LAOH_FOCUS;
            if (focus->capabilityFlags().test(CapabilityFlag::RelativeRect))
                state.flags |= LAOH_RELATIVE;
            state.x = r.left();
            state.y = r.top();
            state.width = r.width();
            state.height = r.height();
        }
        // Keep a partial frame and the latest geometry only.
        outgoing.resize(outgoing.size() % sizeof(state));
        outgoing.append(reinterpret_cast<const char *>(&state), sizeof(state));
        flush();
    }

    void changed(InputContext *ic, EventType type) {
        if (type == EventType::InputContextFocusOut || type == EventType::InputContextDestroyed) {
            if (ic != focus) return;
            if (type == EventType::InputContextDestroyed) marked = false;
            ic = nullptr;
        } else if (type != EventType::InputContextFocusIn && ic != focus) {
            return;
        }
        bool next = eligible(ic);
        if (focus != ic || enabled != next || type == EventType::InputContextReset) {
            clearMark();
            ++generation;
            focus = ic;
            enabled = next;
            if (enabled && !announcedFocus) {
                announcedFocus = true;
                fprintf(stderr, "LAOH input context ready\n");
            }
        }
        notify();
    }

    void edit(const LAOHEdit &header, const std::string &text) {
        if (header.generation != generation || !enabled || !eligible(focus)) return;
        if (header.action == LAOH_MARK && !text.empty()) {
            if (!focus->isPreeditEnabled()) return;
            Text preedit(text, TextFormatFlags(TextFormatFlag::Underline) | TextFormatFlag::DontCommit);
            preedit.setCursor(header.cursor);
            marked = true;
            focus->inputPanel().setClientPreedit(preedit);
            focus->updatePreedit();
        } else {
            clearMark();
            if (header.action == LAOH_COMMIT && !text.empty()) focus->commitString(text);
        }
    }

    void receive() {
        char buf[8192];
        while (peer >= 0) {
            auto n = recv(peer, buf, sizeof(buf), 0);
            if (n < 0 && errno == EINTR) continue;
            if (n < 0 && errno == EAGAIN) return;
            if (n <= 0) return disconnect();
            incoming.append(buf, n);
            while (incoming.size() >= sizeof(LAOHEdit)) {
                LAOHEdit header;
                memcpy(&header, incoming.data(), sizeof(header));
                if (header.version != LAOH_IME_VERSION || header.bytes > LAOH_TEXT_LIMIT ||
                    header.cursor > header.bytes || header.action > LAOH_CANCEL) return disconnect();
                if (!connected) {
                    if (header.action != LAOH_HELLO || header.bytes) return disconnect();
                    connected = true;
                    incoming.erase(0, sizeof(header));
                    fprintf(stderr, "LAOH input connected\n");
                    continue;
                }
                if (header.action == LAOH_HELLO) return disconnect();
                if (incoming.size() < sizeof(header) + header.bytes) break;
                auto text = incoming.substr(sizeof(header), header.bytes);
                incoming.erase(0, sizeof(header) + header.bytes);
                if (!utf8::validate(text) || text.find('\0') != std::string::npos ||
                    (header.cursor < header.bytes && (text[header.cursor] & 0xc0) == 0x80))
                    return disconnect();
                edit(header, text);
            }
        }
    }

public:
    explicit MacInput(AddonManager *manager) {
        for (auto type : {EventType::InputContextFocusIn, EventType::InputContextFocusOut,
                          EventType::InputContextDestroyed, EventType::InputContextReset,
                          EventType::InputContextCapabilityChanged, EventType::InputContextCursorRectChanged}) {
            watchers.push_back(manager->instance()->watchEvent(type, EventWatcherPhase::PreInputMethod,
                [this, type](Event &e) { changed(static_cast<InputContextEvent &>(e).inputContext(), type); }));
        }
        sockaddr_un address{};
        address.sun_family = AF_UNIX;
        strcpy(address.sun_path, "/run/laoh-input");
        listener = socket(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
        if (listener < 0 || bind(listener, reinterpret_cast<sockaddr *>(&address), sizeof(address)) ||
            listen(listener, 1)) {
            if (listener >= 0) close(listener);
            throw std::runtime_error("Cannot listen on private input socket");
        }
        auto loop = manager->eventLoop();
        acceptSource = loop->addIOEvent(listener, IOEventFlag::In, [this, loop](auto *, int, auto) {
            peer = accept4(listener, nullptr, nullptr, SOCK_NONBLOCK | SOCK_CLOEXEC);
            if (peer < 0) return true;
            acceptSource->setEnabled(false);
            channel = loop->addIOEvent(peer, IOEventFlag::In, [this](auto *, int, IOEventFlags events) {
                if (events.test(IOEventFlag::In)) receive();
                if (peer >= 0 && events.test(IOEventFlag::Out)) flush();
                if (events.test(IOEventFlag::Err) || events.test(IOEventFlag::Hup)) disconnect();
                return peer >= 0;
            });
            notify();
            return true;
        });
    }

    ~MacInput() override {
        channel.reset();
        acceptSource.reset();
        if (peer >= 0) close(peer);
        if (listener >= 0) close(listener);
    }
};

struct Factory final : AddonFactory {
    AddonInstance *create(AddonManager *manager) override { return new MacInput(manager); }
};
}
FCITX_ADDON_FACTORY(Factory)
