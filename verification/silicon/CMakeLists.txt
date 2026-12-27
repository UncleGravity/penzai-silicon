find_package(Python3 REQUIRED COMPONENTS Interpreter)
add_custom_command(OUTPUT paired.hpp
    COMMAND Python3::Interpreter "${CMAKE_CURRENT_SOURCE_DIR}/paired.py" paired.hpp
    DEPENDS paired.py VERBATIM)
add_executable(shohin-diagnose diagnose.cpp paired.hpp)
target_include_directories(shohin-diagnose PRIVATE "${CMAKE_CURRENT_BINARY_DIR}")
target_link_libraries(shohin-diagnose PRIVATE shohin_runtime shohin_warnings)
set_target_properties(shohin-diagnose PROPERTIES RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}")
