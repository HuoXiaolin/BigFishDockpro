// Dispatch the pinned PresentMon console entry point in the Dock worker.
#include <windows.h>

int wmain(int argc, wchar_t** argv);

extern "C" __declspec(dllexport) int WINAPI DockComponentMainW(int argc, wchar_t** argv) {
    return wmain(argc, argv);
}
