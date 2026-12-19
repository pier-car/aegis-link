// Exercise the real tracker loop and packet writer without network access.
#define AEGIS_INPROC_TEST
#include "../tracking_system/main.cpp"

int main() {
    zmq::context_t ctx(1);
    zmq::socket_t source(ctx, zmq::socket_type::xpub);
    zmq::socket_t sink(ctx, zmq::socket_type::sub);
    source.bind("inproc://source");
    sink.set(zmq::sockopt::subscribe, "");
    sink.connect("inproc://output");
    source.set(zmq::sockopt::rcvtimeo, 2000);
    sink.set(zmq::sockopt::rcvtimeo, 100);
    std::jthread worker([&] { run_stream(ctx, "inproc://source", "inproc://output"); });
    zmq::message_t subscription;
    const auto ready = source.recv(subscription);
    unsigned int count = 0;
    for (unsigned int i = 1; ready && i <= 120 && count < 100; ++i) {
        TrackPacket sample{};
        sample.schema_version = AEGIS_SCHEMA_V;
        sample.packet_id = i;
        sample.producer_id = AEGIS_PRODUCER_SIMULATOR;
        sample.timestamp_ns = 1'700'000'000'000'000'007ULL + i * 10'000'000ULL;
        source.send(zmq::buffer(&sample, sizeof(sample)), zmq::send_flags::none);
        zmq::message_t record;
        if (sink.recv(record)) {
            std::cout.write(static_cast<const char*>(record.data()), record.size());
            ++count;
        } else if (count) {
            break;
        }
    }
    g_running.store(false);
    return count == 100 ? 0 : 1;
}
