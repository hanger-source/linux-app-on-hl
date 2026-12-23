// SPDX-License-Identifier: Apache-2.0
#pragma once

// Private to the copy built for Linux App on HL. The host arguments and
// names never change guest argv, environment, file resolution or permissions.
#define LAOH_MAX_IMAGES 64
#define LAOH_CHILD_ARGS (3 + 2 * LAOH_MAX_IMAGES)

int laoh_name_option(int argc, char **argv);
int laoh_name_start(int argc, char **argv, const char *entry);
int laoh_name_child_args(char **out);
void laoh_name_exec(const char *resolved, const char *requested);
