
import networkx as nx

# Create network topology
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


def manage_route(source, destination, failed_link):

    print("\n=== FRIDAY AI ROUTE MANAGER ===")

    # Show original route
    old_route = nx.shortest_path(network, source, destination)

    print("\nOriginal Route:")
    print(" -> ".join(old_route))

    # Simulate link failure
    device1, device2 = failed_link

    print(f"\nFailure detected: {device1} - {device2}")

    if network.has_edge(device1, device2):
        network.remove_edge(device1, device2)

    # Calculate alternate route
    try:
        new_route = nx.shortest_path(network, source, destination)

        print("\nNew Route Calculated:")
        print(" -> ".join(new_route))

        print("\nNetwork Status: RECOVERED")
        print("FRIDAY AI: Backup route activated!")

    except nx.NetworkXNoPath:
        print("\nNo alternate route available.")
        print("Network Status: DOWN")


# Test route management
manage_route("h1", "h2", ("s1", "s2"))
