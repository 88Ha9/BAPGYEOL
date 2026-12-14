cmake_minimum_required(VERSION 3.16)
project(bapgyeol_bridge CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE RelWithDebInfo)
endif()
add_compile_options(-Wall -Wextra)

find_package(CURL REQUIRED)
find_package(nlohmann_json 3.9 REQUIRED)

add_library(translator
  src/stm_link.cpp src/translator.cpp src/translator_command.cpp src/translator_meal.cpp
  src/translator_motor.cpp src/translator_server.cpp src/translator_state.cpp)
target_include_directories(translator PUBLIC src)
target_link_libraries(translator PUBLIC nlohmann_json::nlohmann_json)

add_executable(bapgyeol_bridge
  src/main.cpp src/control_socket.cpp src/serial_port.cpp src/server_api.cpp src/state_file.cpp)
target_link_libraries(bapgyeol_bridge PRIVATE translator CURL::libcurl)
install(TARGETS bapgyeol_bridge RUNTIME DESTINATION bin)

enable_testing()
add_executable(test_translator tests/test_translator.cpp)
target_link_libraries(test_translator PRIVATE translator)
add_test(NAME translator COMMAND test_translator)
