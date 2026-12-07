// SPDX-License-Identifier: MIT
#include <cassert>
#include <cstring>
#include <map>
#include <string>
#include "../tailnet/shim/TailnetProvision.h"
#include "../tailnet/shim/ReaderIdentity.h"
std::map<std::string, std::string> values;
bool failCommit = false;
int nvs_open(const char* ns, int, int* h) { assert(std::string(ns) == "tailnet"); *h=1; return ESP_OK; }
int nvs_get_str(int, const char* key, char* out, size_t* size) {
  auto it=values.find(key);
  if (it==values.end() || it->second.size()+1 > *size) return ESP_ERR_NVS_NOT_FOUND;
  std::strcpy(out,it->second.c_str()); return ESP_OK;
}
int nvs_erase_key(int, const char* key) { return values.erase(key) ? ESP_OK : ESP_ERR_NVS_NOT_FOUND; }
int nvs_commit(int) { return failCommit ? 2 : ESP_OK; }
void nvs_close(int) {}
int main() {
  tailnet_provision::Config config;
  config.load(); assert(!config.key() && !config.deviceName()); config.connected();
  values={{"auth_key","synthetic-secret"},{"device_name","synthetic"},{"reader_id","synthetic-reader"}};
  config.load(); assert(std::strcmp(config.key(),"synthetic-secret")==0);
  assert(std::strcmp(config.deviceName(),"synthetic")==0);
  assert(values.count("auth_key")); // init alone is not success
  failCommit=true; config.connected(); assert(config.pending);
  failCommit=false; config.connected(); assert(!config.pending && !values.count("auth_key"));
  assert(std::strcmp(config.key(),"synthetic-secret")==0); // pointer retained for MicroLink renewal
  char reader[32]; assert(tailnet_reader_identity(reader,sizeof(reader)));
  assert(std::strcmp(reader,"synthetic-reader")==0);
  values.clear(); config.load(); assert(!config.key());
  assert(!tailnet_reader_identity(reader,sizeof(reader)));
}
