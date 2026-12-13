#include <arpa/inet.h>
#include <chrono>
#include <cerrno>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <iomanip>
#include <iostream>
#include <netdb.h>
#include <poll.h>
#include <sstream>
#include <string>
#include <sys/socket.h>
#include <sys/types.h>
#include <unistd.h>

namespace {

std::string json_escape(const std::string& input) {
    std::ostringstream out;
    for (unsigned char c : input) {
        switch (c) {
            case '"':  out << "\\\""; break;
            case '\\': out << "\\\\"; break;
            case '\n': out << "\\n"; break;
            case '\r': out << "\\r"; break;
            case '\t': out << "\\t"; break;
            default:
                if (c < 0x20) {
                    out << "\\u00" << std::hex << std::setw(2) << std::setfill('0') << static_cast<int>(c);
                } else {
                    out << static_cast<char>(c);
                }
        }
    }
    return out.str();
}

void print_result(const std::string& host,
                  int port,
                  bool reachable,
                  double latency_ms,
                  const std::string& error_code,
                  const std::string& message) {
    std::cout << "{"
              << "\"host\":\"" << json_escape(host) << "\","
              << "\"port\":" << port << ","
              << "\"reachable\":" << (reachable ? "true" : "false") << ","
              << "\"latency_ms\":" << std::fixed << std::setprecision(2) << latency_ms << ","
              << "\"error_code\":\"" << json_escape(error_code) << "\","
              << "\"message\":\"" << json_escape(message) << "\""
              << "}\n";
}

bool parse_port(const std::string& s, int& out_port) {
    if (s.empty()) return false;
    char* end = nullptr;
    errno = 0;
    long val = std::strtol(s.c_str(), &end, 10);
    if (errno != 0 || end == s.c_str() || *end != '\0' || val < 1 || val > 65535) {
        return false;
    }
    out_port = static_cast<int>(val);
    return true;
}

bool parse_timeout_ms(const std::string& s, int& out_ms) {
    if (s.empty()) return false;
    char* end = nullptr;
    errno = 0;
    long val = std::strtol(s.c_str(), &end, 10);
    if (errno != 0 || end == s.c_str() || *end != '\0' || val < 10 || val > 60000) {
        return false;
    }
    out_ms = static_cast<int>(val);
    return true;
}

}  // namespace

int main(int argc, char* argv[]) {
    if (argc < 3 || argc > 4) {
        std::string host = (argc >= 2) ? argv[1] : "";
        print_result(host, 0, false, 0.0, "INVALID_ARGS",
                     "Usage: tcp_probe <host> <port> [timeout_ms]");
        return 2;
    }

    std::string host = argv[1];
    int port = 0;
    int timeout_ms = 2000;

    if (!parse_port(argv[2], port)) {
        print_result(host, 0, false, 0.0, "INVALID_PORT",
                     "Port must be an integer between 1 and 65535");
        return 2;
    }

    if (argc == 4 && !parse_timeout_ms(argv[3], timeout_ms)) {
        print_result(host, port, false, 0.0, "INVALID_TIMEOUT",
                     "Timeout must be between 10 and 60000 ms");
        return 2;
    }

    struct addrinfo hints {};
    hints.ai_family = AF_UNSPEC;
    hints.ai_socktype = SOCK_STREAM;

    struct addrinfo* res = nullptr;
    std::string port_str = std::to_string(port);
    int gai_err = getaddrinfo(host.c_str(), port_str.c_str(), &hints, &res);
    if (gai_err != 0 || res == nullptr) {
        print_result(host, port, false, 0.0, "DNS_ERROR", gai_strerror(gai_err));
        return 1;
    }

    auto start = std::chrono::steady_clock::now();
    bool connected = false;
    std::string last_err_code = "CONNECT_FAILED";
    std::string last_err_msg = "Unable to connect to target";

    for (struct addrinfo* rp = res; rp != nullptr; rp = rp->ai_next) {
        int sockfd = ::socket(rp->ai_family, rp->ai_socktype | SOCK_NONBLOCK, rp->ai_protocol);
        if (sockfd < 0) {
            last_err_code = "SOCKET_ERROR";
            last_err_msg = std::strerror(errno);
            continue;
        }

        int rc = ::connect(sockfd, rp->ai_addr, rp->ai_addrlen);
        if (rc == 0) {
            connected = true;
            ::close(sockfd);
            break;
        }

        if (errno != EINPROGRESS) {
            last_err_code = (errno == ECONNREFUSED) ? "CONNECTION_REFUSED" : "CONNECT_ERROR";
            last_err_msg = std::strerror(errno);
            ::close(sockfd);
            continue;
        }

        struct pollfd pfd {};
        pfd.fd = sockfd;
        pfd.events = POLLOUT;

        int poll_rc = ::poll(&pfd, 1, timeout_ms);
        if (poll_rc > 0) {
            int so_err = 0;
            socklen_t len = sizeof(so_err);
            if (::getsockopt(sockfd, SOL_SOCKET, SO_ERROR, &so_err, &len) == 0 && so_err == 0) {
                connected = true;
                ::close(sockfd);
                break;
            }
            last_err_code = (so_err == ECONNREFUSED) ? "CONNECTION_REFUSED" : "CONNECT_ERROR";
            last_err_msg = std::strerror(so_err != 0 ? so_err : errno);
        } else if (poll_rc == 0) {
            last_err_code = "TIMEOUT";
            last_err_msg = "Connection timed out";
        } else {
            last_err_code = "POLL_ERROR";
            last_err_msg = std::strerror(errno);
        }

        ::close(sockfd);
    }

    freeaddrinfo(res);

    auto end = std::chrono::steady_clock::now();
    double elapsed_ms = std::chrono::duration<double, std::milli>(end - start).count();

    if (connected) {
        print_result(host, port, true, elapsed_ms, "", "OK");
        return 0;
    }

    print_result(host, port, false, elapsed_ms, last_err_code, last_err_msg);
    return 1;
}