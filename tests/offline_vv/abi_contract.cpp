// Compile only. Including the header also checks its size, alignment and offsets.
#include "shared/messages.h"

#include <climits>
#include <cstddef>
#include <limits>
#include <type_traits>

static_assert(CHAR_BIT == 8);
static_assert(sizeof(double) == 8 && std::numeric_limits<double>::is_iec559);
static_assert(std::is_standard_layout_v<TrackPacket>);
static_assert(std::is_trivially_copyable_v<TrackPacket>);
static_assert(sizeof(TrackPacket) == 128 && alignof(TrackPacket) == 64);
static_assert(AEGIS_SCHEMA_V == 1);
static_assert(std::is_same_v<decltype(TrackPacket::state), double[6]>);
static_assert(std::is_same_v<decltype(TrackPacket::cov_diag), double[6]>);
static_assert(offsetof(TrackPacket, _padding) == 116);
static_assert(sizeof(TrackPacket::_padding) == 12);
