import socket
import time
import sys
import csv
import datetime
import os

PROXY_HOST  = '127.0.0.1'                                                    
PROXY_PORT  = 8080           # Must match PROXY_PORT in proxy.py

SERVER_HOST = '127.0.0.1'                               
SERVER_PORT = 9000           # Must match UDP_PORT in webserver.py

UDP_COUNT   = 10             
UDP_TIMEOUT = 1.0            

CSV_FILE    = 'qos_results.csv'   # Output CSV file for UDP QoS results

def mode_tcp(url='/index.html'):
    """
    HTTP mode: sends a GET request to the Proxy and prints the response.    
    change the default url parameter when calling this
    e.g. mode_tcp('/about.html') to request a different page
    """
    print(f"\n[TCP MODE] Sending GET {url} via Proxy ({PROXY_HOST}:{PROXY_PORT})")
    print("-" * 60)

    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.connect((PROXY_HOST, PROXY_PORT))

        # Build a proper HTTP GET request        
        request = (
            f"GET {url} HTTP/1.1\r\n"
            f"Host: {PROXY_HOST}:{PROXY_PORT}\r\n"
            f"Connection: close\r\n"
            f"\r\n"
        )
        s.send(request.encode())

        # Receive the full response
        response = b''
        while True:
            chunk = s.recv(4096)
            if not chunk:
                break
            response += chunk
        s.close()

        # Split headers and body
        if b'\r\n\r\n' in response:
            headers, body = response.split(b'\r\n\r\n', 1)
            print("[HEADERS]")
            print(headers.decode('utf-8', errors='ignore'))
            print("\n[BODY]")            
            print(body.decode('utf-8', errors='ignore')[:2000])
        else:
            print(response.decode('utf-8', errors='ignore'))

    except ConnectionRefusedError:
        print(f"ERROR: Could not connect to Proxy at {PROXY_HOST}:{PROXY_PORT}")
        print("Make sure proxy.py is running first!")
    except Exception as e:
        print(f"ERROR: {e}")

def mode_udp():
    """
    QoS mode: sends UDP ping packets to the server and measures:
    - RTT (Round Trip Time) per packet
    - Packet Loss %
    - Jitter (standard deviation of RTT differences)
    - Throughput

    Also writes per-packet results and summary statistics to a CSV file.
    """
    print(f"\n[UDP MODE] Sending {UDP_COUNT} pings to {SERVER_HOST}:{SERVER_PORT}")
    print("-" * 60)

    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(UDP_TIMEOUT)

    rtt_list = []       # Stores RTT for each successful packet
    lost = 0            # Count of timed-out packets
    total_bytes = 0     # Total payload bytes successfully echoed
    test_start = time.time()

    # Stores per-packet results for CSV export
    packet_results = []

    for seq in range(1, UDP_COUNT + 1):
        # Build payload: "Ping <seq> <timestamp>"
        timestamp = time.time()
        payload = f"Ping {seq} {timestamp}".encode()

        try:
            s.sendto(payload, (SERVER_HOST, SERVER_PORT))
            recv_data, _ = s.recvfrom(1024)
            recv_time = time.time()

            rtt = (recv_time - timestamp) * 1000  # Convert to ms
            rtt_list.append(rtt)
            total_bytes += len(recv_data)
            print(f"  Packet {seq:>2}: RTT = {rtt:.2f} ms")

            packet_results.append({
                'seq': seq,
                'status': 'OK',
                'rtt_ms': f"{rtt:.2f}",
                'bytes': len(recv_data)
            })

        except socket.timeout:
            lost += 1
            print(f"  Packet {seq:>2}: Request timed out")

            packet_results.append({
                'seq': seq,
                'status': 'TIMEOUT',
                'rtt_ms': '',
                'bytes': 0
            })
        

    s.close()
    test_duration = time.time() - test_start

    # --- Calculate statistics ---
    print("\n" + "=" * 60)
    print("QoS STATISTICS")
    print("=" * 60)

    if rtt_list:
        min_rtt = min(rtt_list)
        max_rtt = max(rtt_list)
        avg_rtt = sum(rtt_list) / len(rtt_list)

        # Jitter = standard deviation of consecutive RTT differences
        if len(rtt_list) > 1:
            diffs = [abs(rtt_list[i] - rtt_list[i-1]) for i in range(1, len(rtt_list))]
            avg_diff = sum(diffs) / len(diffs)
            jitter = (sum((d - avg_diff) ** 2 for d in diffs) / len(diffs)) ** 0.5
        else:
            jitter = 0.0

        # Throughput in kbps
        throughput_kbps = (total_bytes * 8) / test_duration / 1000

        loss_percent = (lost / UDP_COUNT) * 100

        print(f"  Packets Sent     : {UDP_COUNT}")
        print(f"  Packets Received : {UDP_COUNT - lost}")
        print(f"  Packet Loss      : {loss_percent:.1f}%")
        print(f"  RTT Min          : {min_rtt:.2f} ms")
        print(f"  RTT Avg          : {avg_rtt:.2f} ms")
        print(f"  RTT Max          : {max_rtt:.2f} ms")
        print(f"  Jitter           : {jitter:.2f} ms")
        print(f"  Throughput       : {throughput_kbps:.2f} kbps")

        summary = {
            'packets_sent': UDP_COUNT,
            'packets_received': UDP_COUNT - lost,
            'packet_loss_percent': f"{loss_percent:.1f}",
            'rtt_min_ms': f"{min_rtt:.2f}",
            'rtt_avg_ms': f"{avg_rtt:.2f}",
            'rtt_max_ms': f"{max_rtt:.2f}",
            'jitter_ms': f"{jitter:.2f}",
            'throughput_kbps': f"{throughput_kbps:.2f}"
        }
    else:
        print("  All packets lost! Server may be down or firewall is blocking UDP.")
        print(f"  Packet Loss: 100%")

        summary = {
            'packets_sent': UDP_COUNT,
            'packets_received': 0,
            'packet_loss_percent': '100.0',
            'rtt_min_ms': '',
            'rtt_avg_ms': '',
            'rtt_max_ms': '',
            'jitter_ms': '',
            'throughput_kbps': '0.00'
        }

    print("=" * 60)

    # --- Write results to CSV ---
    save_qos_to_csv(packet_results, summary)
    print(f"\n[INFO] QoS results saved to '{CSV_FILE}'")

def save_qos_to_csv(packet_results, summary):
    """
    Appends one UDP QoS test session to the CSV file.
    Each row in the CSV represents one packet, followed by a summary
    row for the whole session, separated by a blank line.
    The file is created with headers if it doesn't exist yet.
    """
    file_exists = os.path.exists(CSV_FILE)
    timestamp = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    with open(CSV_FILE, 'a', newline='') as f:
        writer = csv.writer(f)

        if not file_exists:
            writer.writerow(['session_timestamp', 'seq', 'status', 'rtt_ms', 'bytes'])

        # Per-packet rows
        for pkt in packet_results:
            writer.writerow([
                timestamp,
                pkt['seq'],
                pkt['status'],
                pkt['rtt_ms'],
                pkt['bytes']
            ])

        # Summary row for this session
        writer.writerow([
            timestamp,
            'SUMMARY',
            f"sent={summary['packets_sent']}",
            f"received={summary['packets_received']}",
            f"loss%={summary['packet_loss_percent']}"
        ])
        writer.writerow([
            timestamp,
            'SUMMARY',
            f"rtt_min={summary['rtt_min_ms']}",
            f"rtt_avg={summary['rtt_avg_ms']}",
            f"rtt_max={summary['rtt_max_ms']}"
        ])
        writer.writerow([
            timestamp,
            'SUMMARY',
            f"jitter={summary['jitter_ms']}",
            f"throughput_kbps={summary['throughput_kbps']}",
            ''
        ])
        writer.writerow([])  # Blank line separator between sessions

# --- Entry point ---
if __name__ == '__main__':
    # Usage:
    #   python client.py -mode tcp
    #   python client.py -mode tcp /about.html
    #   python client.py -mode udp

    if len(sys.argv) < 3:
        print("Usage:")
        print("  python client.py -mode tcp")
        print("  python client.py -mode tcp /page.html")
        print("  python client.py -mode udp")
        sys.exit(1)

    if sys.argv[1] == '-mode':
        mode = sys.argv[2].lower()

        if mode == 'tcp':
            # default page to request
            url = sys.argv[3] if len(sys.argv) > 3 else '/index.html'
            mode_tcp(url)

        elif mode == 'udp':
            mode_udp()

        else:
            print(f"Unknown mode '{mode}'. Use 'tcp' or 'udp'.")
    else:
        print("Usage: python client.py -mode tcp|udp")