// STM32에 명령을 한 번에 하나씩 보내고 응답을 기다린다. 답이 없으면 같은 id로 다시 보낸다.
#pragma once

#include <cstdint>
#include <deque>
#include <functional>
#include <string>

#include <nlohmann/json.hpp>

class StmLink {
 public:
  using json = nlohmann::json;
  using Reply = std::function<void(const json &)>;  // 응답. 끝내 답이 없으면 null
  using Send = std::function<void(const std::string &line)>;

  // now: 부르는 쪽이 갱신하는 지금 시각(ms)
  StmLink(Send send, const int64_t &now, int first_id) : send_(std::move(send)), now_(now), next_id_(first_id) {}

  // 보낸 id를 돌려준다. 연결이 없거나 너무 많이 쌓였으면 done(null)을 바로 부른다
  int request(const std::string &cmd, const json &fields, Reply done);
  void on_reply(const json &m);
  // 응답이 늦으면 다시 보낸다. 끝내 답이 없으면 on_timeout(cmd) 뒤에 done(null)
  void tick(const std::function<void(const std::string &cmd)> &on_timeout);
  void drop_all();  // 기다리던 명령을 모두 done(null)로 끝낸다

  void set_connected(bool connected) { connected_ = connected; }
  bool connected() const { return connected_; }
  bool idle() const { return requests_.empty(); }
  int next_id() const { return next_id_; }  // 다음 request가 쓸 id

 private:
  struct Request {
    int id;
    std::string cmd;
    std::string line;
    int tries;
    int64_t sent_ms;
    Reply done;
  };

  void send_front();
  Request pop_front();  // 맨 앞을 빼고 다음 명령을 보낸다

  Send send_;
  const int64_t &now_;
  int next_id_;
  bool connected_ = false;
  std::deque<Request> requests_;
};
