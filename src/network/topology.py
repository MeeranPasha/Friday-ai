
import networkx as nx

# Create FRIDAY AI network
network = nx.Graph()

# Create hosts and switches
devices = ["h1", "s1", "s2", "s3", "s4", "h2"]

network.add_nodes_from(devices)

# Connect network devices
links = [
    ("h1", "s1"),
    ("s1", "s2"),  # Primary
    ("s2", "s4"),
    ("s1", "s3"),  # Backup
    ("s3", "s4"),
    ("s4", "h2")
]

network.add_edges_from(links)

# Display devices
print("\n=== FRIDAY AI NETWORK ===")

print("\nNetwork Devices:")
print(list(network.nodes))

print("\nNetwork Connections:")
for link in network.edges:
    print(link[0], "<---->", link[1])

# Calculate shortest route
route = nx.shortest_path(network, "h1", "h2")

print("\nActive Route:")
print(" -> ".join(route))

# Display all possible simple paths
print("\nAvailable Routes:")
all_routes = list(nx.all_simple_paths(network, "h1", "h2"))

for path in all_routes:
    print(" -> ".join(path))
