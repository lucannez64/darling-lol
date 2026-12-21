// SPDX-License-Identifier: GPL-3.0-only
// Guest libcurl, with an ephemeral CA scoped to this handle only.
#include <curl/curl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct body {
    char data[64];
    size_t used;
};

static size_t receive(char *data, size_t size, size_t count, void *context)
{
    struct body *body = context;
    size_t bytes = size * count;
    if (bytes > sizeof(body->data) - body->used) return 0;
    memcpy(body->data + body->used, data, bytes);
    body->used += bytes;
    return bytes;
}

static int request(CURL *curl, int port, const char *path, CURLcode expected, const char *payload)
{
    struct body body = {0};
    char url[128];
    snprintf(url, sizeof(url), "https://127.0.0.1:%d/%s", port, path);
    if (curl_easy_setopt(curl, CURLOPT_URL, url) ||
        curl_easy_setopt(curl, CURLOPT_WRITEDATA, &body)) return 1;
    CURLcode result = curl_easy_perform(curl);
    long status = 0;
    curl_easy_getinfo(curl, CURLINFO_RESPONSE_CODE, &status);
    printf("%s result=%d status=%ld bytes=%zu\n", path, result, status, body.used);
    if (result != expected || status != (expected == CURLE_PEER_FAILED_VERIFICATION ? 0 : 200))
        return 1;
    return body.used != strlen(payload) || memcmp(body.data, payload, body.used);
}

int main(int argc, char **argv)
{
    if (argc != 3) return 2;
    int port = atoi(argv[1]);
    CURL *curl = curl_easy_init();
    if (!curl || curl_easy_setopt(curl, CURLOPT_PROXY, "") ||
        curl_easy_setopt(curl, CURLOPT_TIMEOUT, 6L) ||
        curl_easy_setopt(curl, CURLOPT_WRITEFUNCTION, receive)) return 1;
    // The same server must fail under default trust and succeed with the local CA.
    if (request(curl, port, "untrusted", CURLE_PEER_FAILED_VERIFICATION, "") ||
        curl_easy_setopt(curl, CURLOPT_CAINFO, argv[2]) ||
        request(curl, port, "complete", CURLE_OK, "voice-ready")) return 1;
    puts("HTTPS_PASS");
    if (request(curl, port, "cut", CURLE_PARTIAL_FILE, "voice-") ||
        request(curl, port, "retry", CURLE_OK, "voice-ready")) return 1;
    curl_easy_cleanup(curl);
    puts("RECOVERY_PASS");
    return 0;
}
