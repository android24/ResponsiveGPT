/* Print the SDK's ABI; do not infer a kernel struct layout from the Python version. */
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <stddef.h>
#include <stdio.h>

#define FIELD(key, member) printf(",\"" key "\":[%zu,%zu]", \
    offsetof(struct tcp_connection_info, member), sizeof(((struct tcp_connection_info *)0)->member))

int main(void) {
    printf("{\"option\":%d,\"size\":%zu", TCP_CONNECTION_INFO, sizeof(struct tcp_connection_info));
    FIELD("retrans_packets", tcpi_txretransmitpackets);
    FIELD("retrans_bytes", tcpi_txretransmitbytes);
    FIELD("rtt_ms", tcpi_rttcur);
    puts("}");
    return 0;
}
