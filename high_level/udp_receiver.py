import json
import socket


def main():
    address = ("127.0.0.1", 9000)

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(address)
        sock.settimeout(0.2)

        print(f"Listening on UDP {address}")
        print("Press Ctrl+C to stop.")

        try:
            while True:
                try:
                    data, source = sock.recvfrom(65535)
                except socket.timeout:
                    continue

                packet = json.loads(data.decode("utf-8"))
                print(json.dumps(packet, ensure_ascii=False))

        except KeyboardInterrupt:
            print("\nUDP receiver stopped.")


if __name__ == "__main__":
    main()