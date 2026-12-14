#include "serial_port.h"

#include <cerrno>
#include <fcntl.h>
#include <glob.h>
#include <poll.h>
#include <sys/ioctl.h>
#include <termios.h>
#include <unistd.h>

namespace {
constexpr size_t kMaxLine = 4096;
}

std::string SerialPort::find() {
  for (const char *pattern : {"/dev/serial/by-id/*STMicroelectronics*", "/dev/cu.usbmodem*"}) {
    glob_t g{};
    std::string found;
    if (glob(pattern, 0, nullptr, &g) == 0 && g.gl_pathc == 1) found = g.gl_pathv[0];
    globfree(&g);
    if (!found.empty()) return found;
  }
  return "";
}

bool SerialPort::open(const std::string &path) {
  close();
  fd_ = ::open(path.c_str(), O_RDWR | O_NOCTTY | O_NONBLOCK | O_CLOEXEC);
  if (fd_ < 0) return false;
  termios t{};
  // TIOCEXCL: 다른 프로그램이 같은 STM32를 함께 열어 응답을 가로채지 못하게 한다
  if (tcgetattr(fd_, &t) != 0 || ioctl(fd_, TIOCEXCL) != 0) {
    close();
    return false;
  }
  cfmakeraw(&t);
  t.c_cflag |= CLOCAL | CREAD;
  cfsetspeed(&t, B115200);
  if (tcsetattr(fd_, TCSANOW, &t) != 0) {
    close();
    return false;
  }
  tcflush(fd_, TCIFLUSH);
  return true;
}

void SerialPort::close() {
  if (fd_ >= 0) ::close(fd_);
  fd_ = -1;
  buffer_.clear();
}

bool SerialPort::send_line(const std::string &line) {
  std::string data = line + "\n";
  size_t sent = 0;
  while (sent < data.size()) {
    ssize_t n = ::write(fd_, data.data() + sent, data.size() - sent);
    if (n > 0) {
      sent += static_cast<size_t>(n);
    } else if (n < 0 && errno == EINTR) {
      continue;
    } else if (n < 0 && errno == EAGAIN) {
      pollfd p{fd_, POLLOUT, 0};
      if (poll(&p, 1, 500) <= 0) return false;
    } else {
      return false;
    }
  }
  return true;
}

bool SerialPort::read_lines(std::vector<std::string> &lines) {
  char chunk[512];
  for (;;) {
    ssize_t n = ::read(fd_, chunk, sizeof chunk);
    if (n < 0 && errno == EINTR) continue;
    if (n < 0 && errno == EAGAIN) break;
    if (n <= 0) return false;
    buffer_.append(chunk, static_cast<size_t>(n));
    size_t end;
    while ((end = buffer_.find('\n')) != std::string::npos) {
      std::string line = buffer_.substr(0, end);
      buffer_.erase(0, end + 1);
      if (!line.empty() && line.back() == '\r') line.pop_back();
      if (!line.empty()) lines.push_back(line);
    }
    if (buffer_.size() > kMaxLine) buffer_.clear();
  }
  return true;
}
