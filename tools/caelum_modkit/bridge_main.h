// Command-line entry for the native bridges: wide paths on Windows, UTF-8 bytes elsewhere.
#pragma once
#include <cstdio>
#include <cstdlib>
#include <string>
#ifdef _WIN32
#include <cwchar>
using bchar = wchar_t;
using bstring = std::wstring;
#define BARG(text) L##text
#define BRIDGE_MAIN int wmain(int argc, wchar_t** argv)
inline FILE* bridge_open(const bchar* path, bool write) { return _wfopen(path, write ? L"wb" : L"rb"); }
inline int bridge_int(const bchar* text) { return _wtoi(text); }
#else
using bchar = char;
using bstring = std::string;
#define BARG(text) text
#define BRIDGE_MAIN int main(int argc, char** argv)
inline FILE* bridge_open(const bchar* path, bool write) { return fopen(path, write ? "wb" : "rb"); }
inline int bridge_int(const bchar* text) { return atoi(text); }
#endif
