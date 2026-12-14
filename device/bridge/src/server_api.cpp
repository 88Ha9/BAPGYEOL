#include "server_api.h"

#include <stdexcept>

#include <curl/curl.h>

static size_t append(char *data, size_t size, size_t count, void *out) {
  auto *text = static_cast<std::string *>(out);
  if (text->size() + size * count > 1 << 20) return 0;  // 이 API의 응답은 아주 짧다
  text->append(data, size * count);
  return size * count;
}

ServerApi::ServerApi(const std::string &server, const std::string &device_key) : base_(server) {
  while (!base_.empty() && base_.back() == '/') base_.pop_back();
  base_ += "/api/v1/device";
  curl_global_init(CURL_GLOBAL_DEFAULT);
  curl_ = curl_easy_init();
  if (!curl_) throw std::runtime_error("curl을 준비하지 못했습니다");
  curl_slist *h = curl_slist_append(nullptr, "Content-Type: application/json");
  headers_ = curl_slist_append(h, ("X-Device-Key: " + device_key).c_str());
}

ServerApi::~ServerApi() {
  curl_slist_free_all(static_cast<curl_slist *>(headers_));
  curl_easy_cleanup(curl_);
  curl_global_cleanup();
}

ApiResult ServerApi::call(const std::string &method, const std::string &path, const json &body) {
  auto *curl = static_cast<CURL *>(curl_);
  std::string url = base_ + path, sent = body.is_null() ? "" : body.dump(), received;
  ApiResult result;

  curl_easy_reset(curl);
  curl_easy_setopt(curl, CURLOPT_URL, url.c_str());
  curl_easy_setopt(curl, CURLOPT_CUSTOMREQUEST, method.c_str());
  curl_easy_setopt(curl, CURLOPT_HTTPHEADER, static_cast<curl_slist *>(headers_));
  if (!body.is_null()) curl_easy_setopt(curl, CURLOPT_POSTFIELDS, sent.c_str());
  curl_easy_setopt(curl, CURLOPT_WRITEFUNCTION, append);
  curl_easy_setopt(curl, CURLOPT_WRITEDATA, &received);
  curl_easy_setopt(curl, CURLOPT_CONNECTTIMEOUT, 2L);
  curl_easy_setopt(curl, CURLOPT_TIMEOUT, 5L);
  curl_easy_setopt(curl, CURLOPT_NOSIGNAL, 1L);
  curl_easy_setopt(curl, CURLOPT_NOPROXY, "*");  // 서버는 같은 Pi에 있다. 키를 프록시로 보내지 않는다
  if (curl_easy_perform(curl) != CURLE_OK) return result;

  long status = 0;
  curl_easy_getinfo(curl, CURLINFO_RESPONSE_CODE, &status);
  result.status = static_cast<int>(status);
  json reply = json::parse(received, nullptr, false);
  if (reply.is_object() && reply.value("success", json()) == true) {
    result.data = reply.value("data", json());
    return result;
  }
  result.code = "BAD_RESPONSE";
  if (reply.is_object() && reply.contains("error") && reply["error"].is_object() &&
      reply["error"].contains("code") && reply["error"]["code"].is_string())
    result.code = reply["error"]["code"].get<std::string>();
  if (result.ok()) result.status = 502;  // 200인데 밥결 서버의 응답이 아니다
  return result;
}
