# Test lõi firmware trên máy tính (không cần bo). Chạy lần đầu 29/09/2026 (g++ 16.1.0, cmake 4.4.1), xem docs/PHAN_CUNG_VA_HIEU_CHUAN.md.
#   cmake -S test/host -B build/host -DCMAKE_BUILD_TYPE=Release && cmake --build build/host --config Release
#   ctest --test-dir build/host -C Release --output-on-failure
# (--config/-C cho generator nhiều cấu hình như Visual Studio, mặc định trên Windows khi có VS; Ninja/Makefile bỏ qua.)
cmake_minimum_required(VERSION 3.20)   # ctest --test-dir có từ 3.20
project(esp32_vehicle_host_tests CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CORE ${CMAKE_CURRENT_SOURCE_DIR}/../../src/core)
add_executable(host_tests
  test_main.cpp
  ${CORE}/crc16.cpp
  ${CORE}/cobs.cpp
  ${CORE}/protocol.cpp
  ${CORE}/vehicle_core.cpp
  ${CORE}/speed_estimator.cpp
  ${CORE}/tof_bank.cpp
  ${CORE}/imu_bank.cpp)
target_include_directories(host_tests PRIVATE ${CORE})
if(MSVC)
  target_compile_options(host_tests PRIVATE /W4)
else()
  target_compile_options(host_tests PRIVATE -Wall -Wextra)
endif()
# MinGW: liên kết tĩnh libstdc++/libgcc. Không thì exe nạp libstdc++-6.dll đầu tiên trên PATH; trong Git Bash đó là bản
# cũ của Git (C:\Program Files\Git\mingw64\bin), và bản build có tối ưu segfault ngay ở std::ifstream (đo 29/09/2026).
if(MINGW)
  target_link_options(host_tests PRIVATE -static)
endif()

enable_testing()
# Mã thoát: 0 = đạt, 1 = có check lệch, 2 = không mở được tệp vector.
# Đường dẫn tương đối tránh mất dấu tiếng Việt ở argv của chương trình C++ trên Windows.
configure_file(${CMAKE_CURRENT_SOURCE_DIR}/../vectors.json ${CMAKE_CURRENT_BINARY_DIR}/vectors.json COPYONLY)
add_test(NAME vectors COMMAND host_tests vectors.json)

add_executable(low_drive_profile_tests
  low_drive_profile.cpp
  ${CORE}/crc16.cpp ${CORE}/cobs.cpp ${CORE}/protocol.cpp ${CORE}/vehicle_core.cpp)
target_include_directories(low_drive_profile_tests PRIVATE ${CORE})
if(MSVC)
  target_compile_options(host_tests PRIVATE /utf-8)
  target_compile_options(low_drive_profile_tests PRIVATE /W4 /utf-8)
else()
  target_compile_options(low_drive_profile_tests PRIVATE -Wall -Wextra)
endif()
if(MINGW)
  target_link_options(low_drive_profile_tests PRIVATE -static)
endif()
add_test(NAME low_drive_profile COMMAND low_drive_profile_tests)

add_executable(mt6701_acquisition_tests mt6701_acquisition.cpp ${CORE}/speed_estimator.cpp)
target_include_directories(mt6701_acquisition_tests PRIVATE ${CORE})
if(MSVC)
  target_compile_options(mt6701_acquisition_tests PRIVATE /W4 /utf-8)
else()
  target_compile_options(mt6701_acquisition_tests PRIVATE -Wall -Wextra)
endif()
if(MINGW)
  target_link_options(mt6701_acquisition_tests PRIVATE -static)
endif()
add_test(NAME mt6701_acquisition COMMAND mt6701_acquisition_tests)

add_executable(diagnostic_recorder_tests diagnostic_recorder.cpp
  ${CORE}/diagnostic_recorder.cpp ${CORE}/crc16.cpp ${CORE}/cobs.cpp)
target_include_directories(diagnostic_recorder_tests PRIVATE ${CORE})
if(MSVC)
  target_compile_options(diagnostic_recorder_tests PRIVATE /W4 /utf-8)
else()
  target_compile_options(diagnostic_recorder_tests PRIVATE -Wall -Wextra)
endif()
if(MINGW)
  target_link_options(diagnostic_recorder_tests PRIVATE -static)
endif()
add_test(NAME diagnostic_recorder COMMAND diagnostic_recorder_tests)

add_executable(diagnostic_runtime_tests diagnostic_runtime.cpp
  ${CORE}/diagnostic_recorder.cpp ${CORE}/crc16.cpp ${CORE}/cobs.cpp)
target_include_directories(diagnostic_runtime_tests PRIVATE fakes ${CORE}/.. ${CORE})
if(MSVC)
  target_compile_options(diagnostic_runtime_tests PRIVATE /W4 /utf-8)
else()
  target_compile_options(diagnostic_runtime_tests PRIVATE -Wall -Wextra)
endif()
if(MINGW)
  target_link_options(diagnostic_runtime_tests PRIVATE -static)
endif()
add_test(NAME diagnostic_runtime COMMAND diagnostic_runtime_tests)

foreach(trace_target IN ITEMS motion_trace_protocol motion_trace_gate)
  add_executable(${trace_target}_tests ${trace_target}.cpp
    ${CORE}/motion_trace_protocol.cpp ${CORE}/vehicle_core.cpp ${CORE}/protocol.cpp ${CORE}/crc16.cpp ${CORE}/cobs.cpp)
  target_include_directories(${trace_target}_tests PRIVATE ${CORE})
  if(MSVC)
    target_compile_options(${trace_target}_tests PRIVATE /W4 /utf-8)
  else()
    target_compile_options(${trace_target}_tests PRIVATE -Wall -Wextra)
  endif()
  if(MINGW)
    target_link_options(${trace_target}_tests PRIVATE -static)
  endif()
  add_test(NAME ${trace_target} COMMAND ${trace_target}_tests)
endforeach()

add_executable(motion_trace_runtime_tests motion_trace_runtime.cpp
  ${CORE}/motion_trace_protocol.cpp ${CORE}/diagnostic_recorder.cpp ${CORE}/vehicle_core.cpp
  ${CORE}/protocol.cpp ${CORE}/crc16.cpp ${CORE}/cobs.cpp)
target_include_directories(motion_trace_runtime_tests PRIVATE fakes ${CORE}/.. ${CORE})
if(MSVC)
  target_compile_options(motion_trace_runtime_tests PRIVATE /W4 /utf-8)
else()
  target_compile_options(motion_trace_runtime_tests PRIVATE -Wall -Wextra)
endif()
if(MINGW)
  target_link_options(motion_trace_runtime_tests PRIVATE -static)
endif()
add_test(NAME motion_trace_runtime COMMAND motion_trace_runtime_tests)

add_executable(supervised_candidate_tests supervised_candidate.cpp
  ${CORE}/vehicle_core.cpp ${CORE}/protocol.cpp ${CORE}/crc16.cpp ${CORE}/cobs.cpp)
target_include_directories(supervised_candidate_tests PRIVATE ${CORE})
if(MSVC)
  target_compile_options(supervised_candidate_tests PRIVATE /W4 /utf-8)
else()
  target_compile_options(supervised_candidate_tests PRIVATE -Wall -Wextra)
endif()
if(MINGW)
  target_link_options(supervised_candidate_tests PRIVATE -static)
endif()
add_test(NAME supervised_candidate COMMAND supervised_candidate_tests)

add_executable(ground_trial_tests ground_trial.cpp
  ${CORE}/vehicle_core.cpp ${CORE}/protocol.cpp ${CORE}/crc16.cpp ${CORE}/cobs.cpp)
target_include_directories(ground_trial_tests PRIVATE ${CORE})
if(MSVC)
  target_compile_options(ground_trial_tests PRIVATE /W4 /utf-8)
else()
  target_compile_options(ground_trial_tests PRIVATE -Wall -Wextra)
endif()
if(MINGW)
  target_link_options(ground_trial_tests PRIVATE -static)
endif()
add_test(NAME ground_trial COMMAND ground_trial_tests)
