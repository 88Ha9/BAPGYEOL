#pragma once

#include <string>

#include "translator.h"

// 밥결 서버의 급식기 API (/api/v1/device). 기기 키는 로그에 남기지 않는다.
class ServerApi {
 public:
  ServerApi(const std::string &server, const std::string &device_key);
  ~ServerApi();
  ServerApi(const ServerApi &) = delete;
  ServerApi &operator=(const ServerApi &) = delete;

  ApiResult call(const std::string &method, const std::string &path, const json &body);

 private:
  std::string base_;
  void *curl_;
  void *headers_ = nullptr;
};
