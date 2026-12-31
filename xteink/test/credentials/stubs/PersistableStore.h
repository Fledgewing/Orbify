#pragma once
#include <ArduinoJson.h>
template <class T> class PersistableStore {
public:
  static T &getInstance() {
    static T instance;
    return instance;
  }
  void ensureLoaded() const {}
  bool saveToFile() const { return true; }

protected:
  void requestResave() {}
};
