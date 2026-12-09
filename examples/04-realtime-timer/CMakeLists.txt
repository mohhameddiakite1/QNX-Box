cmake_minimum_required(VERSION 3.20)
project(realtime-timer C)

# qnx-box init reads the first add_executable() name as the artifact name:
# the build must produce .qnx-box/build/realtime-timer.
add_executable(realtime-timer main.c)
