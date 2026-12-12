cmake_minimum_required(VERSION 3.20)
project(hello-qnx C)

# qnx-box init reads the first add_executable() name as the artifact name:
# the build must produce .qnx-box/build/hello-qnx.
add_executable(hello-qnx main.c)
