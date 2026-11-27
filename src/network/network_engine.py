
import networkx as nx

# =====================================
# 1. CREATE NETWORK TOPOLOGY
# =====================================

network = nx.Graph()

all_links = [
    ("h1", "s1"),
    ("s1", "s2"),
    ("s2", "s4"),
    ("s1", "s3"),
    ("s3", "s4"),
    ("s4", "h2")
]

network.add_edges_from(all_links)

source = "h1"
destination = "h2"


# =====================================
# 2. NETWORK MONITOR
# =====================================

def monitor_network():

    print("\n=== NETWORK MONITOR ===")

    active_links = 0
    failed_links = 0

    for device1, device2 in all_links:

        if network.has_edge(device1, device2):
            print(f"{device1} <--> {device2}: UP")
            active_links += 1

        else:
            print(f"{device1} <--> {device2}: DOWN")
            failed_links += 1

    availability = (active_links / len(all_links)) * 100

    print("\nTotal Links:", len(all_links))
    print("Active Links:", active_links)
    print("Failed Links:", failed_links)
    print(f"Availability: {availability:.2f}%")

    return failed_links


# =====================================
# 3. CHECK NETWORK ROUTE
# =====================================

def check_route():

    try:
        route = nx.shortest_path(
            network,
            source,
            destination
        )

        print("\nActive Route:")
        print(" -> ".join(route))

        return True

    except nx.NetworkXNoPath:

        print("\nNo route available!")
        return False


# =====================================
# 4. FAILURE SIMULATION
# =====================================

def simulate_failure(device1, device2):

    print("\n=== FAILURE SIMULATION ===")

    print(f"Simulating failure: {device1} - {device2}")

    if network.has_edge(device1, device2):

        network.remove_edge(device1, device2)

        print("Failure detected successfully!")

    else:

        print("Link is already unavailable.")


# =====================================
# 5. AUTOMATIC RECOVERY
# =====================================

def recover_network():

    print("\n=== FRIDAY AI RECOVERY ENGINE ===")

    if check_route():

        print("\nNetwork Status: HEALTHY")

    else:

        print("\nSearching for backup route...")

        print("Network Status: DOWN")
        print("No alternate route found.")

        return

    print("\nFRIDAY AI: Network communication verified.")
    print("Network Status: RECOVERED")


# =====================================
# 6. MAIN PROGRAM
# =====================================

print("\n================================")
print("       FRIDAY AI NETWORK")
print("================================")

print("\nNetwork Devices:")
print(list(network.nodes))

print("\nInitial Network Status:")

monitor_network()
check_route()

# Simulate primary link failure
simulate_failure("s1", "s2")

# Check network after failure
monitor_network()

# Recover using alternate route
recover_network()

print("\n================================")
print("       NETWORK TEST COMPLETE")
print("================================")
