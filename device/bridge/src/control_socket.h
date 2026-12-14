#pragma once

#include <functional>
#include <map>
#include <string>
#include <vector>

#include <poll.h>

// 카메라 프로그램이 명령을 보내는 유닉스 소켓. 한 줄을 보내면 한 줄로 답한다.
class ControlSocket {
 public:
  using Reply = std::function<void(const std::string &)>;
  using Handler = std::function<void(const std::string &line, Reply)>;

  ControlSocket(const std::string &path, Handler handler);
  ~ControlSocket();

  void add_fds(std::vector<pollfd> &fds) const;
  void handle(const std::vector<pollfd> &fds);

  // 떠 있는 프로그램에 명령 하나를 보내고 답을 받는다. 실패하면 빈 문자열
  static std::string ask(const std::string &path, const std::string &line);

 private:
  struct Client {
    int fd;
    std::string buffer;
  };
  bool read_client(int key);

  std::string path_;
  Handler handler_;
  int fd_ = -1;
  int next_key_ = 0;
  std::map<int, Client> clients_;  // fd는 다시 쓰일 수 있어 따로 번호를 매긴다
};
