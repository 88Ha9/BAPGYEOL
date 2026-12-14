#include "control_socket.h"

#include <cerrno>
#include <cstring>
#include <fcntl.h>
#include <stdexcept>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <sys/un.h>
#include <unistd.h>

namespace {

constexpr size_t kMaxClients = 8, kMaxLine = 256;

bool make_address(const std::string &path, sockaddr_un &a) {
  a = {};
  a.sun_family = AF_UNIX;
  if (path.empty() || path.size() >= sizeof a.sun_path) return false;
  std::memcpy(a.sun_path, path.c_str(), path.size() + 1);
  return true;
}

int connect_to(const std::string &path) {
  sockaddr_un a;
  if (!make_address(path, a)) return -1;
  int fd = socket(AF_UNIX, SOCK_STREAM, 0);
  if (fd >= 0 && connect(fd, reinterpret_cast<sockaddr *>(&a), sizeof a) != 0) {
    close(fd);
    return -1;
  }
  return fd;
}

}  // namespace

ControlSocket::ControlSocket(const std::string &path, Handler handler) : path_(path), handler_(std::move(handler)) {
  sockaddr_un a;
  if (!make_address(path, a)) throw std::runtime_error("소켓 주소가 너무 깁니다: " + path);
  int other = connect_to(path);
  if (other >= 0) {
    close(other);
    throw std::runtime_error("이미 실행 중입니다: " + path);
  }
  struct stat s;
  if (lstat(path.c_str(), &s) == 0 && S_ISSOCK(s.st_mode)) unlink(path.c_str());  // 지난번에 남은 소켓
  fd_ = socket(AF_UNIX, SOCK_STREAM, 0);
  mode_t old = umask(0177);  // 같은 사용자만 쓸 수 있게
  bool ok = fd_ >= 0 && bind(fd_, reinterpret_cast<sockaddr *>(&a), sizeof a) == 0 && listen(fd_, 4) == 0;
  umask(old);
  if (!ok) throw std::runtime_error("소켓을 만들지 못했습니다: " + path + " (" + std::strerror(errno) + ")");
  fcntl(fd_, F_SETFL, O_NONBLOCK);
}

ControlSocket::~ControlSocket() {
  for (auto &c : clients_) close(c.second.fd);
  if (fd_ >= 0) close(fd_);
  unlink(path_.c_str());
}

void ControlSocket::add_fds(std::vector<pollfd> &fds) const {
  fds.push_back({fd_, POLLIN, 0});
  for (auto &c : clients_) fds.push_back({c.second.fd, POLLIN, 0});
}

void ControlSocket::handle(const std::vector<pollfd> &fds) {
  for (auto &p : fds) {
    if (p.revents == 0 || p.fd == fd_) continue;
    for (auto it = clients_.begin(); it != clients_.end(); ++it) {
      if (it->second.fd != p.fd) continue;
      if (!read_client(it->first)) {
        close(it->second.fd);
        clients_.erase(it);
      }
      break;
    }
  }
  int fd;
  while ((fd = accept(fd_, nullptr, nullptr)) >= 0) {
    if (clients_.size() >= kMaxClients) {
      close(fd);
      continue;
    }
    fcntl(fd, F_SETFL, O_NONBLOCK);
    clients_[next_key_++] = {fd, ""};
  }
}

bool ControlSocket::read_client(int key) {
  Client &c = clients_.at(key);
  char chunk[256];
  ssize_t n = read(c.fd, chunk, sizeof chunk);
  if (n < 0 && (errno == EAGAIN || errno == EINTR)) return true;
  if (n <= 0) return false;
  c.buffer.append(chunk, static_cast<size_t>(n));
  size_t end;
  while ((end = c.buffer.find('\n')) != std::string::npos) {
    std::string line = c.buffer.substr(0, end);
    c.buffer.erase(0, end + 1);
    handler_(line, [this, key](const std::string &reply) {
      auto it = clients_.find(key);  // 답을 기다리는 동안 끊고 갔을 수 있다
      if (it == clients_.end()) return;
      std::string out = reply + "\n";
      if (write(it->second.fd, out.data(), out.size()) < 0) it->second.buffer.clear();
    });
  }
  return c.buffer.size() <= kMaxLine;
}

std::string ControlSocket::ask(const std::string &path, const std::string &line) {
  int fd = connect_to(path);
  if (fd < 0) return "";
  timeval limit{20, 0};  // sit은 서버가 느리면 15초까지 걸린다
  setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &limit, sizeof limit);
  std::string out = line + "\n", in;
  char ch;
  if (write(fd, out.data(), out.size()) == static_cast<ssize_t>(out.size()))
    while (read(fd, &ch, 1) == 1 && ch != '\n') in += ch;
  close(fd);
  return in;
}
