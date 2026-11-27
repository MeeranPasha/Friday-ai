
import networkx as nx

# All expected network connections
all_links = [
    ("h1", "s1"),
    ("s1", "s2"),
    ("s2", "s4"),
    ("s1", "s3"),
    ("s3", "s4"),
    ("s4", "h2")
]

# Create network
network = nx.Graph()
network.add_edges_from(all_links)


def monitor_network():
    print("\n=== FRIDAY AI NETWORK MONITOR ===")

    active_links = 0
    failed_links = 0

    print("\nConnection Health:")

    for device1, device2 in all_links:
        if network.has_edge(device1, device2):
            print(f"{device1} <--> {device2} : UP")
            active_links += 1
        else:
            print(f"{device1} <--> {device2} : DOWN")
            failed_links += 1

    total_links = len(all_links)
    availability = (active_links / total_links) * 100

    print("\n=== NETWORK REPORT ===")
    print("Total Links:", total_links)
    print("Active Links:", active_links)
    print("Failed Links:", failed_links)
    print(f"Network Availability: {availability:.2f}%")

    if failed_links == 0:
        print("Network Status: HEALTHY")
    else:
        print("Network Status: WARNING")


# First monitoring check
monitor_network()

# Simulate a link failure
print("\nSimulating failure of s1 - s2...")
network.remove_edge("s1", "s2")

# Monitor again
monitor_network()
