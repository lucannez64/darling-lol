// SPDX-License-Identifier: GPL-3.0-only
// Minimal RFC 6455 client for the two fixed loopback exchanges in run.py.
#include <arpa/inet.h>
#include <openssl/evp.h>
#include <openssl/sha.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

static int exchange(int fd, unsigned port, int retry)
{
    struct sockaddr_in address = {0};
    address.sin_family = AF_INET;
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    address.sin_port = htons(port);
    if (connect(fd, (struct sockaddr *)&address, sizeof(address))) return 1;

    unsigned char nonce[16], key[25], digest[SHA_DIGEST_LENGTH], accept[29];
    char buf[512], expected[128];
    arc4random_buf(nonce, sizeof(nonce));
    EVP_EncodeBlock(key, nonce, sizeof(nonce));
    int n = snprintf(buf, sizeof(buf), "%s258EAFA5-E914-47DA-95CA-C5AB0DC85B11", key);
    SHA1((unsigned char *)buf, n, digest);
    EVP_EncodeBlock(accept, digest, sizeof(digest));
    snprintf(expected, sizeof(expected), "\r\nSec-WebSocket-Accept: %s\r\n", accept);
    n = snprintf(buf, sizeof(buf),
        "GET /%s HTTP/1.1\r\nHost: 127.0.0.1:%u\r\nUpgrade: websocket\r\n"
        "Connection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: %s\r\n\r\n",
        retry ? "retry" : "drop", port, key);
    if (send(fd, buf, n, 0) != n) return 1;
    for (size_t i = 0; i < sizeof(buf) - 1; ++i) {
        if (recv(fd, buf + i, 1, 0) != 1) return 1;
        buf[i+1] = 0;
        if (strstr(buf, "\r\n\r\n")) break;
    }
    if (strncmp(buf, "HTTP/1.1 101 ", 13) || !strstr(buf, expected) ||
        !strstr(buf, "\r\nUpgrade: websocket\r\n") || !strstr(buf, "\r\nConnection: Upgrade\r\n"))
        return 1;

    unsigned char frame[10] = {0x82, 0x84};
    arc4random_buf(frame + 2, 4);
    for (int i = 0; i < 4; ++i) frame[6+i] = frame[2+i] ^ "ping"[i];
    if (send(fd, frame, sizeof(frame), 0) != sizeof(frame)) return 1;
    // First connection drops halfway through the frame. Never accept a partial reply.
    ssize_t got = recv(fd, buf, 6, MSG_WAITALL);
    if (!retry) return got != 4 || memcmp(buf, "\x82\x04po", 4);
    if (got != 6 || memcmp(buf, "\x82\x04pong", 6)) return 1;
    if (recv(fd, buf, 2, MSG_WAITALL) != 2 || memcmp(buf, "\x88\x00", 2)) return 1;
    frame[0] = 0x88;
    frame[1] = 0x80;
    arc4random_buf(frame + 2, 4);
    return send(fd, frame, 6, 0) != 6;
}

int main(int argc, char **argv)
{
    if (argc != 2) return 2;
    for (int i = 0; i < 2; ++i) {
        int fd = socket(AF_INET, SOCK_STREAM, 0);
        if (fd < 0 || exchange(fd, atoi(argv[1]), i)) return 1;
        close(fd);
    }
    puts("WEBSOCKET_PASS");
    return 0;
}
