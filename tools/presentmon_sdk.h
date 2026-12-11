// Windows SDK declarations missing from the LLVM-MinGW ETW/D3D headers.
#pragma once
#include <windows.h>
#include <evntprov.h>
#include <tdh.h>
#include <cfloat>
#include <thread>

// Use Clang's uuid attribute support for PresentMon's generated providers.
#undef __uuidof

#ifndef EVENT_FILTER_TYPE_EVENT_ID
#define EVENT_FILTER_TYPE_EVENT_ID 0x80000200
#define MAX_EVENT_FILTER_EVENT_ID_COUNT 64
struct EVENT_FILTER_EVENT_ID {
    BOOLEAN FilterIn;
    UCHAR Reserved;
    USHORT Count;
    USHORT Events[ANYSIZE_ARRAY];
};
#endif

#ifndef EVENT_ENABLE_PROPERTY_IGNORE_KEYWORD_0
#define EVENT_ENABLE_PROPERTY_IGNORE_KEYWORD_0 0x00000010
#endif

// Values from the Windows SDK's TDH_INTYPE enumeration.
enum {
    TDH_INTYPE_UNICODESTRING = 1,
    TDH_INTYPE_ANSISTRING = 2,
    TDH_INTYPE_INT8 = 3,
    TDH_INTYPE_UINT8 = 4,
    TDH_INTYPE_INT16 = 5,
    TDH_INTYPE_UINT16 = 6,
    TDH_INTYPE_INT32 = 7,
    TDH_INTYPE_UINT32 = 8,
    TDH_INTYPE_POINTER = 16,
    TDH_INTYPE_SID = 19,
    TDH_INTYPE_SIZET = 308,
    TDH_INTYPE_WBEMSID = 310,
};

inline constexpr auto DecodingSourceTlg = static_cast<DECODING_SOURCE>(3);

inline const wchar_t* TEI_PROPERTY_NAME(const TRACE_EVENT_INFO* event, const EVENT_PROPERTY_INFO* property) {
    return property->NameOffset
        ? reinterpret_cast<const wchar_t*>(reinterpret_cast<const char*>(event) + property->NameOffset)
        : nullptr;
}
