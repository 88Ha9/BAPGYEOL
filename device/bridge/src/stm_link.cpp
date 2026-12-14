#include "stm_link.h"

#include "translator_internal.h"

namespace {
constexpr int64_t kReplyMs = 1000;  // STM32 응답을 기다리는 시간. 넘으면 같은 id로 다시 보낸다
constexpr int kTries = 3;
constexpr size_t kMaxRequests = 16;
}  // namespace

int StmLink::request(const std::string &cmd, const json &fields, Reply done) {
  int id = next_id_++;
  if (!connected_ || requests_.size() >= kMaxRequests) {
    done(nullptr);
    return id;
  }
  json body = fields;
  body["id"] = id;
  body["cmd"] = cmd;
  requests_.push_back({id, cmd, body.dump(), 0, now_, std::move(done)});
  if (requests_.size() == 1) send_front();
  return id;
}

void StmLink::send_front() {
  Request &r = requests_.front();
  r.tries++;
  r.sent_ms = now_;
  send_(r.line);
}

StmLink::Request StmLink::pop_front() {
  Request r = std::move(requests_.front());
  requests_.pop_front();
  if (!requests_.empty()) send_front();
  return r;
}

void StmLink::on_reply(const json &m) {
  // 다시 보낸 명령의 답이 두 번 올 수 있으므로 기다리는 id만 받는다
  if (requests_.empty() || bridge::whole(m, "id") != requests_.front().id) return;
  pop_front().done(m);
}

void StmLink::tick(const std::function<void(const std::string &cmd)> &on_timeout) {
  if (requests_.empty() || now_ - requests_.front().sent_ms < kReplyMs) return;
  if (requests_.front().tries < kTries) {
    send_front();
    return;
  }
  on_timeout(requests_.front().cmd);
  pop_front().done(nullptr);
}

void StmLink::drop_all() {
  auto waiting = std::move(requests_);
  requests_.clear();
  for (auto &r : waiting) r.done(nullptr);
}
