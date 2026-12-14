#pragma once

#include <string>
#include <vector>

// STM32 USB CDC 포트. 한 줄씩 주고받는다.
class SerialPort {
 public:
  ~SerialPort() { close(); }

  static std::string find();  // STM32를 하나만 찾으면 그 주소, 아니면 빈 문자열

  bool open(const std::string &path);
  void close();
  bool is_open() const { return fd_ >= 0; }
  int fd() const { return fd_; }

  bool send_line(const std::string &line);            // 실패하면 거짓
  bool read_lines(std::vector<std::string> &lines);   // 연결이 끊겼으면 거짓

 private:
  int fd_ = -1;
  std::string buffer_;
};
