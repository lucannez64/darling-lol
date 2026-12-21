// SPDX-License-Identifier: GPL-3.0-only
// Exercise the same loopback path on Linux in CI and on Darwin under Darling.
#include <arpa/inet.h>
#include <net/if.h>
#include <netinet/in.h>
#include <poll.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#ifdef __APPLE__
#include <sys/sockio.h>
#endif
#include <unistd.h>

static int exchange(int receiver, const struct sockaddr_in *address, int sequence)
{
    int sender = socket(AF_INET, SOCK_DGRAM, 0);
    if (sender < 0) return 1;

    // 10 ms of generated mono PCM at 48 kHz. Never open an audio device.
    short pcm[480], received[481];
    for (int i = 0; i < 480; ++i)
        pcm[i] = ((i + sequence) % 48 - 24) * 1024;
    ssize_t sent = sendto(sender, pcm, sizeof(pcm), 0,
                          (const struct sockaddr *)address, sizeof(*address));
    close(sender);
    struct pollfd wait = {receiver, POLLIN, 0};
    return sent != sizeof(pcm) || poll(&wait, 1, 2000) != 1 ||
           !(wait.revents & POLLIN) ||
           recv(receiver, received, sizeof(received), 0) != sizeof(pcm) ||
           memcmp(received, pcm, sizeof(pcm)) != 0;
}

int main(void)
{
    struct sockaddr_in address = {0};
    address.sin_family = AF_INET;
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    socklen_t length = sizeof(address);
    int fd = socket(AF_INET, SOCK_DGRAM, 0);
    if (fd < 0 || bind(fd, (struct sockaddr *)&address, length) ||
        getsockname(fd, (struct sockaddr *)&address, &length)) {
        perror("UDP loopback setup");
        return 1;
    }

    for (int i = 0; i < 64; ++i) {
        char buffer[8192];
        struct ifconf config = {0};
        config.ifc_len = sizeof(buffer);
        config.ifc_buf = buffer;
        if (ioctl(fd, SIOCGIFCONF, &config) < 0) {
            perror("SIOCGIFCONF");
            return 1;
        }
        if (config.ifc_len <= 0 || config.ifc_len > (int)sizeof(buffer) ||
            exchange(fd, &address, i)) {
            fprintf(stderr, "Interface or datagram failure at packet %d\n", i);
            return 1;
        }
    }
    close(fd);
    puts("DATAGRAM_PASS");
    return 0;
}
