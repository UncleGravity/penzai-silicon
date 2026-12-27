cmake_minimum_required(VERSION 3.22...3.27)
project(shohin_runtime LANGUAGES CXX)

option(SHOHIN_WITH_VERILATOR "Build the Shohin RTL simulator" ON)
option(SHOHIN_WITH_GGML "Build the stock llama.cpp backend plugin" OFF)
option(SHOHIN_SANITIZERS "Enable ASan and UBSan" OFF)
option(SHOHIN_BUILD_TESTS "Build native runtime tests" ${PROJECT_IS_TOP_LEVEL})

set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)
set(CMAKE_CXX_VISIBILITY_PRESET hidden)
set(CMAKE_VISIBILITY_INLINES_HIDDEN ON)
get_filename_component(root "${CMAKE_CURRENT_SOURCE_DIR}/.." ABSOLUTE)
set(tests "${root}/verification/runtime")

add_library(shohin_warnings INTERFACE)
target_compile_options(shohin_warnings INTERFACE
    -Wall -Wextra -Wpedantic -Wconversion -Wshadow -Werror -fno-exceptions -fno-rtti)
if(SHOHIN_SANITIZERS)
    target_compile_options(shohin_warnings INTERFACE -fsanitize=address,undefined -fno-omit-frame-pointer)
    target_link_options(shohin_warnings INTERFACE -fsanitize=address,undefined)
endif()

add_library(shohin_runtime STATIC
    core/packing.cpp core/asic_tiler.cpp
    drivers/asic_wire.cpp drivers/cpu_ref.cpp drivers/asic_verilator.cpp
    drivers/asic_kr260.cpp drivers/mmio.cpp)
target_include_directories(shohin_runtime PUBLIC include)
target_compile_features(shohin_runtime PUBLIC cxx_std_20)
target_link_libraries(shohin_runtime PRIVATE shohin_warnings)

if(SHOHIN_WITH_VERILATOR)
    find_program(VERILATOR_BIN verilator REQUIRED)
    execute_process(COMMAND "${VERILATOR_BIN}" --getenv VERILATOR_ROOT
        OUTPUT_VARIABLE VERILATOR_ROOT OUTPUT_STRIP_TRAILING_WHITESPACE COMMAND_ERROR_IS_FATAL ANY)
    find_package(verilator REQUIRED HINTS "${VERILATOR_ROOT}")
    set(rtl "${root}/hardware/ip/accelerator")

    # The bridge test and the simulator must exercise the same endpoint.
    function(shohin_verilate name top)
        add_library(${name} STATIC)
        target_include_directories(${name} SYSTEM INTERFACE
            "${VERILATOR_ROOT}/include" "${VERILATOR_ROOT}/include/vltstd")
        verilate(${name} TOP_MODULE ${top} PREFIX V${top}
            DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/${top}"
            SOURCES ${ARGN}
                "${rtl}/core/fp32_weight_unpack.sv"
                "${rtl}/core/fp32_block_scaler.sv"
                "${rtl}/core/fp32_epilogue.sv"
                "${rtl}/core/fp32_matmul_engine.sv"
                "${rtl}/core/fp32_memory_controller.sv"
                "${rtl}/platform/link_frontend.sv"
                "${rtl}/platform/fp32_bank_arbiter.sv"
                "${rtl}/platform/matmul_scratchpad.sv"
                "${rtl}/platform/fp32_matmul_endpoint.sv"
            VERILATOR_ARGS -j 0 --Wno-fatal -DBEHAVIORAL_SRAM -DSYNCHRONOUS_STATE_RESET
                -DMATMUL_SINGLE_LOAD_INGRESS -DFP32_PHASE_GATES)
        target_compile_options(${name} PRIVATE -O2 -fno-exceptions -w)
        if(SHOHIN_SANITIZERS)
            target_compile_options(${name} PRIVATE -fsanitize=address,undefined)
        endif()
    endfunction()

    shohin_verilate(shohin_asic_rtl fp32_matmul_endpoint)
    set_source_files_properties(drivers/asic_verilator.cpp PROPERTIES COMPILE_OPTIONS "-frtti")
    target_compile_definitions(shohin_runtime PUBLIC SHOHIN_WITH_VERILATOR=1)
    target_link_libraries(shohin_runtime PUBLIC shohin_asic_rtl)
endif()

function(runtime_program name source)
    add_executable(${name} "${source}")
    target_link_libraries(${name} PRIVATE shohin_runtime shohin_warnings)
endfunction()

runtime_program(shohin_project workers/project.cpp)
runtime_program(shohin_bench workers/shohin_bench.cpp)
runtime_program(audio_ffn workers/audio_ffn.cpp)

if(SHOHIN_BUILD_TESTS)
    enable_testing()
    function(runtime_test name)
        runtime_program(${name} "${tests}/${name}.cpp")
        add_test(NAME ${name} COMMAND ${name})
        set_tests_properties(${name} PROPERTIES LABELS cpp)
    endfunction()

    runtime_test(test_packing)
    runtime_test(test_asic_wire)
    add_test(NAME audio_ffn_reuse COMMAND audio_ffn --backend ref --frames 4)
    set_tests_properties(audio_ffn_reuse PROPERTIES LABELS cpp)
    if(SHOHIN_WITH_VERILATOR)
        shohin_verilate(shohin_bridge_rtl asic_bridge_cosim_top
            "${tests}/asic_bridge_cosim_top.sv"
            "${root}/hardware/targets/kr260-host/shohin/common/axi_asic_bridge.sv")
        runtime_test(test_asic_bridge_cosim)
        set_source_files_properties("${tests}/test_asic_bridge_cosim.cpp" PROPERTIES COMPILE_OPTIONS "-frtti")
        target_link_libraries(test_asic_bridge_cosim PRIVATE shohin_bridge_rtl)
    endif()
endif()

if(SHOHIN_WITH_GGML)
    if(DEFINED ENV{GGML_SRC_DIR})
        set(ggml_dir "$ENV{GGML_SRC_DIR}")
    elseif(DEFINED ENV{LLAMA_CPP_SRC})
        set(ggml_dir "$ENV{LLAMA_CPP_SRC}/ggml")
    endif()
    set(SHOHIN_GGML_SRC_DIR "${ggml_dir}" CACHE PATH "Stock ggml source containing include/ and src/")
    set(SHOHIN_GGML_LIB_DIR "$ENV{GGML_LIB_DIR}" CACHE PATH "Matching shared ggml libraries")
    if(NOT EXISTS "${SHOHIN_GGML_SRC_DIR}/src/ggml-backend-impl.h" OR NOT IS_DIRECTORY "${SHOHIN_GGML_LIB_DIR}")
        message(FATAL_ERROR "Set SHOHIN_GGML_SRC_DIR and SHOHIN_GGML_LIB_DIR to matching stock ggml sources and libraries")
    endif()
    add_library(ggml-shohin SHARED ggml/ggml_buffer.cpp ggml/ggml_shohin.cpp)
    target_include_directories(ggml-shohin SYSTEM PRIVATE "${SHOHIN_GGML_SRC_DIR}/include" "${SHOHIN_GGML_SRC_DIR}/src")
    target_link_directories(ggml-shohin PRIVATE "${SHOHIN_GGML_LIB_DIR}")
    target_link_libraries(ggml-shohin PRIVATE shohin_runtime shohin_warnings ggml-base)
    if(APPLE)
        target_link_options(ggml-shohin PRIVATE -Wl,-exported_symbol,_ggml_backend_init -Wl,-exported_symbol,_ggml_backend_score)
    else()
        target_link_options(ggml-shohin PRIVATE "-Wl,--version-script=${CMAKE_CURRENT_SOURCE_DIR}/ggml/exports.map")
        set_target_properties(ggml-shohin PROPERTIES BUILD_RPATH "$ORIGIN")
    endif()
    if(SHOHIN_BUILD_TESTS)
        runtime_test(test_ggml_plugin)
        target_include_directories(test_ggml_plugin SYSTEM PRIVATE "${SHOHIN_GGML_SRC_DIR}/include")
        target_link_directories(test_ggml_plugin PRIVATE "${SHOHIN_GGML_LIB_DIR}")
        target_link_libraries(test_ggml_plugin PRIVATE ggml ggml-base)
        target_compile_definitions(test_ggml_plugin PRIVATE SHOHIN_PLUGIN_PATH="$<TARGET_FILE:ggml-shohin>")
        add_dependencies(test_ggml_plugin ggml-shohin)
    endif()
endif()

if(PROJECT_IS_TOP_LEVEL)
    add_subdirectory("${root}/verification/silicon" diagnostics)
endif()
