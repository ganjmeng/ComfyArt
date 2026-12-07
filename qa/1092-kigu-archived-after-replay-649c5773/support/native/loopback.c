#define _GNU_SOURCE
#include <arpa/inet.h>
#include <dlfcn.h>
#include <errno.h>
#include <netdb.h>
#include <stdbool.h>
#include <string.h>
#include <sys/socket.h>

static bool allowed(const struct sockaddr *address) {
    if (!address) return true;
    if (address->sa_family == AF_INET)
        return (ntohl(((const struct sockaddr_in *)address)->sin_addr.s_addr) >> 24) == 127;
    if (address->sa_family == AF_INET6) {
        const struct in6_addr *ip = &((const struct sockaddr_in6 *)address)->sin6_addr;
        return IN6_IS_ADDR_LOOPBACK(ip) || (IN6_IS_ADDR_V4MAPPED(ip) && ip->s6_addr[12] == 127);
    }
    return true;
}

int connect(int fd, const struct sockaddr *address, socklen_t len) {
    if (!allowed(address)) { errno = ENETUNREACH; return -1; }
    int (*original)(int, const struct sockaddr *, socklen_t) = dlsym(RTLD_NEXT, "connect");
    return original(fd, address, len);
}

ssize_t sendto(int fd, const void *data, size_t len, int flags, const struct sockaddr *address, socklen_t addrlen) {
    if (!allowed(address)) { errno = ENETUNREACH; return -1; }
    ssize_t (*original)(int, const void *, size_t, int, const struct sockaddr *, socklen_t) = dlsym(RTLD_NEXT, "sendto");
    return original(fd, data, len, flags, address, addrlen);
}

ssize_t sendmsg(int fd, const struct msghdr *msg, int flags) {
    if (!allowed(msg ? msg->msg_name : 0)) { errno = ENETUNREACH; return -1; }
    ssize_t (*original)(int, const struct msghdr *, int) = dlsym(RTLD_NEXT, "sendmsg");
    return original(fd, msg, flags);
}
