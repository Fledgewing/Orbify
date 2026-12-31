#pragma once
#include <cstdint>
#include <cassert>
constexpr int pdFALSE=0,eInvalid=0;
struct TaskStatus_t{uint32_t ulRunTimeCounter;};
inline uint32_t profileCpu=0;
inline void vTaskGetInfo(void* task,TaskStatus_t* out,int stack,int state){assert(!task&&stack==pdFALSE&&state==eInvalid);out->ulRunTimeCounter=profileCpu;}

#define taskYIELD() ((void)0)
