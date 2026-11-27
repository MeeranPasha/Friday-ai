
import networkx as nx

# Create the network topology
network = nx.Graph()

links = [
    ("h1", "s1"),
    ("s1", "s2"),
    ("s2", "s4"),
    ("s1", "s3"),
    ("s3", "s4"),
    ("s4", "h2")
]

network.add_edges_from(links)

print("=== FRIDAY AI FAILURE DETECTION ===")

# Check the original route
print("\nBefore failure:")
route = nx.shortest_path(network, "h1", "h2")
print("Active Route:", " -> ".join(route))

# Simulate failure of the primary link
print("\nSimulating failure: s1 - s2")

network.remove_edge("s1", "s2")

# Find a new route
print("\nAfter failure:")

try:
    new_route = nx.shortest_path(network, "h1", "h2")
    print("Failure detected: Primary link is unavailable.")
    print("Backup Route:", " -> ".join(new_route))
    print("Network Status: RECOVERED")

except nx.NetworkXNoPath:
    print("No alternate route available.")
    print("Network Status: DOWN")
