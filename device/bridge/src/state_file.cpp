#include "state_file.h"

#include <cstdio>
#include <fstream>
#include <unistd.h>

using nlohmann::json;

json load_state(const std::string &path) {
  std::ifstream in(path);
  if (!in) return nullptr;
  json state = json::parse(in, nullptr, false);
  return state.is_discarded() ? json(nullptr) : state;
}

// 쓰는 도중 전원이 꺼져도 옛 파일이 남도록, 새 파일을 다 쓴 뒤 이름을 바꾼다.
bool save_state(const std::string &path, const json &state) {
  std::string temp = path + ".tmp", text = state.dump(2) + "\n";
  FILE *f = std::fopen(temp.c_str(), "w");
  if (!f) return false;
  bool ok = std::fwrite(text.data(), 1, text.size(), f) == text.size();
  ok = std::fflush(f) == 0 && ok;
  ok = fsync(fileno(f)) == 0 && ok;
  ok = std::fclose(f) == 0 && ok;
  return ok && std::rename(temp.c_str(), path.c_str()) == 0;
}
