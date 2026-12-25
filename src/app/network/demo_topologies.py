"""Ready-made network topology definitions for FRIDAY AI."""

DEMO_TOPOLOGIES = {
    "basic-office": {
        "name": "Basic Office Network",
        "network_type": "Redundant Switch LAN",
        "description": "Two hosts with primary and backup office-switch paths.",
        "devices": [
            {"device_id": "office-host-a", "name": "Office Host A", "device_type": "HOST", "ip_address": "192.168.10.10/24", "properties": {"ip_configuration": {"default_gateway": "192.168.10.1"}}},
            {"device_id": "office-switch", "name": "Office Switch", "device_type": "SWITCH", "ip_address": "192.168.10.1/24"},
            {"device_id": "office-switch-backup", "name": "Backup Office Switch", "device_type": "SWITCH", "ip_address": "192.168.10.2/24"},
            {"device_id": "office-host-b", "name": "Office Host B", "device_type": "HOST", "ip_address": "192.168.10.20/24", "properties": {"ip_configuration": {"default_gateway": "192.168.10.1"}}},
        ],
        "links": [
            {"source": "office-host-a", "target": "office-switch", "weight": 1},
            {"source": "office-switch", "target": "office-host-b", "weight": 1},
            {"source": "office-host-a", "target": "office-switch-backup", "weight": 10},
            {"source": "office-switch-backup", "target": "office-host-b", "weight": 10},
        ],
    },
    "redundant": {
        "name": "Redundant Network",
        "network_type": "Redundant Dual-Router",
        "description": "Primary and backup router paths for automatic link-failure recovery.",
        "devices": [
            {"device_id": "ha", "name": "Host A", "device_type": "HOST", "ip_address": "192.168.1.10/24", "properties": {"ip_configuration": {"default_gateway": "192.168.1.1"}}},
            {"device_id": "sa", "name": "Switch A", "device_type": "SWITCH", "ip_address": "192.168.1.2/24"},
            {"device_id": "ra", "name": "Router A", "device_type": "ROUTER", "ip_address": "192.168.1.1/24", "properties": {
                "interfaces": [
                    {"name": "LAN", "ip_address": "192.168.1.1/24"},
                    {"name": "Gi0-1", "ip_address": "10.0.12.1/30"},
                    {"name": "Gi0-2", "ip_address": "10.0.13.1/30"},
                ],
                "static_routes": [
                    {"destination_cidr": "192.168.2.0/24", "next_hop_device_id": "rb", "metric": 10},
                    {"destination_cidr": "192.168.2.0/24", "next_hop_device_id": "rc", "metric": 20},
                    {"destination_cidr": "10.0.23.0/30", "next_hop_device_id": "rc", "metric": 20},
                ],
            }},
            {"device_id": "rb", "name": "Router B", "device_type": "ROUTER", "ip_address": "192.168.2.1/24", "properties": {
                "interfaces": [
                    {"name": "LAN", "ip_address": "192.168.2.1/24"},
                    {"name": "Gi0-1", "ip_address": "10.0.12.2/30"},
                    {"name": "Gi0-2", "ip_address": "10.0.23.2/30"},
                ],
                "static_routes": [
                    {"destination_cidr": "192.168.1.0/24", "next_hop_device_id": "ra", "metric": 10},
                    {"destination_cidr": "192.168.1.0/24", "next_hop_device_id": "rc", "metric": 20},
                    {"destination_cidr": "10.0.13.0/30", "next_hop_device_id": "rc", "metric": 20},
                ],
            }},
            {"device_id": "rc", "name": "Router C", "device_type": "ROUTER", "ip_address": "10.0.13.2/30", "properties": {
                "interfaces": [
                    {"name": "Gi0-1", "ip_address": "10.0.13.2/30"},
                    {"name": "Gi0-2", "ip_address": "10.0.23.1/30"},
                ],
                "static_routes": [
                    {"destination_cidr": "192.168.1.0/24", "next_hop_device_id": "ra", "metric": 10},
                    {"destination_cidr": "192.168.2.0/24", "next_hop_device_id": "sb", "metric": 10},
                ],
            }},
            {"device_id": "sb", "name": "Switch B", "device_type": "SWITCH", "ip_address": "192.168.2.2/24"},
            {"device_id": "hb", "name": "Host B", "device_type": "HOST", "ip_address": "192.168.2.10/24", "properties": {"ip_configuration": {"default_gateway": "192.168.2.1"}}},
        ],
        "links": [
            {"source": "ha", "target": "sa"},
            {"source": "sa", "target": "ra"},
            {"source": "ra", "target": "rb"},
            {"source": "ra", "target": "rc"},
            {"source": "rc", "target": "rb"},
            {"source": "rc", "target": "sb"},
            {"source": "rb", "target": "sb"},
            {"source": "sb", "target": "hb"},
        ],
    },
    "enterprise-office": {
        "name": "Enterprise Office Network",
        "network_type": "Enterprise Multi-Subnet LAN",
        "description": "Multi-switch enterprise LAN with core routing and a connected server.",
        "devices": [
            {"device_id": "ent-host-a", "name": "Engineering PC", "device_type": "HOST", "ip_address": "10.10.10.10/24", "properties": {"ip_configuration": {"default_gateway": "10.10.10.1"}}},
            {"device_id": "ent-sw-eng", "name": "Engineering Switch", "device_type": "SWITCH", "ip_address": "10.10.10.2/24"},
            {"device_id": "ent-host-b", "name": "Finance PC", "device_type": "HOST", "ip_address": "10.10.20.10/24", "properties": {"ip_configuration": {"default_gateway": "10.10.20.1"}}},
            {"device_id": "ent-sw-fin", "name": "Finance Switch", "device_type": "SWITCH", "ip_address": "10.10.20.2/24"},
            {"device_id": "ent-core", "name": "Enterprise Core", "device_type": "CORE_ROUTER", "ip_address": "10.10.10.1/24", "properties": {
                "interfaces": [
                    {"name": "Gi0-10", "ip_address": "10.10.10.1/24"},
                    {"name": "Gi0-20", "ip_address": "10.10.20.1/24"},
                    {"name": "Gi0-30", "ip_address": "10.10.30.1/24"},
                ],
            }},
            {"device_id": "ent-server", "name": "Enterprise Server", "device_type": "SERVER", "ip_address": "10.10.30.10/24", "properties": {"ip_configuration": {"default_gateway": "10.10.30.1"}}},
            {"device_id": "ent-sw-server", "name": "Server Switch", "device_type": "SWITCH", "ip_address": "10.10.30.2/24"},
        ],
        "links": [
            {"source": "ent-host-a", "target": "ent-sw-eng"},
            {"source": "ent-sw-eng", "target": "ent-core"},
            {"source": "ent-host-b", "target": "ent-sw-fin"},
            {"source": "ent-sw-fin", "target": "ent-core"},
            {"source": "ent-core", "target": "ent-sw-server"},
            {"source": "ent-sw-server", "target": "ent-server"},
        ],
    },
    "college-campus": {
        "name": "College Campus Network",
        "network_type": "Campus Distribution",
        "description": "Campus departments, library, server, and distribution routing.",
        "devices": [
            {"device_id": "campus-host", "name": "Student PC", "device_type": "HOST", "ip_address": "172.16.10.10/24", "properties": {"ip_configuration": {"default_gateway": "172.16.10.1"}}},
            {"device_id": "campus-lib", "name": "Library PC", "device_type": "HOST", "ip_address": "172.16.20.10/24", "properties": {"ip_configuration": {"default_gateway": "172.16.20.1"}}},
            {"device_id": "campus-server", "name": "Campus Server", "device_type": "SERVER", "ip_address": "172.16.30.10/24", "properties": {"ip_configuration": {"default_gateway": "172.16.30.1"}}},
            {"device_id": "campus-sw-a", "name": "Student Switch", "device_type": "SWITCH", "ip_address": "172.16.10.2/24"},
            {"device_id": "campus-sw-b", "name": "Library Switch", "device_type": "SWITCH", "ip_address": "172.16.20.2/24"},
            {"device_id": "campus-dist", "name": "Campus Distribution", "device_type": "L3_SWITCH", "ip_address": "172.16.10.1/24", "properties": {
                "interfaces": [
                    {"name": "Vlan10", "ip_address": "172.16.10.1/24"},
                    {"name": "Vlan20", "ip_address": "172.16.20.1/24"},
                    {"name": "Vlan30", "ip_address": "172.16.30.1/24"},
                ],
            }},
        ],
        "links": [
            {"source": "campus-host", "target": "campus-sw-a"},
            {"source": "campus-sw-a", "target": "campus-dist"},
            {"source": "campus-lib", "target": "campus-sw-b"},
            {"source": "campus-sw-b", "target": "campus-dist"},
            {"source": "campus-dist", "target": "campus-server"},
        ],
    },
    "data-center": {
        "name": "Advanced Data Center Network",
        "network_type": "Spine-Leaf Data Center",
        "description": "Redundant spine-leaf-style data-center topology with application and database servers.",
        "devices": [
            {"device_id": "dc-client", "name": "Data Center Client", "device_type": "HOST", "ip_address": "10.20.0.10/24", "properties": {"ip_configuration": {"default_gateway": "10.20.0.1"}}},
            {"device_id": "dc-edge", "name": "Edge Router", "device_type": "EDGE_ROUTER", "ip_address": "10.20.0.1/24", "properties": {
                "interfaces": [
                    {"name": "Gi0-0", "ip_address": "10.20.0.1/24"},
                    {"name": "Gi0-1", "ip_address": "10.20.1.1/24"},
                    {"name": "Gi0-2", "ip_address": "10.20.2.1/24"},
                ],
                "static_routes": [
                    {"destination_cidr": "10.20.10.0/24", "next_hop_device_id": "dc-spine-a", "metric": 10},
                    {"destination_cidr": "10.20.10.0/24", "next_hop_device_id": "dc-spine-b", "metric": 20},
                    {"destination_cidr": "10.20.20.0/24", "next_hop_device_id": "dc-spine-a", "metric": 10},
                    {"destination_cidr": "10.20.20.0/24", "next_hop_device_id": "dc-spine-b", "metric": 20},
                ],
            }},
            {"device_id": "dc-spine-a", "name": "Spine A", "device_type": "CORE_SWITCH", "ip_address": "10.20.1.2/24", "properties": {
                "interfaces": [
                    {"name": "Gi0-1", "ip_address": "10.20.1.2/24"},
                    {"name": "Gi0-10", "ip_address": "10.20.10.2/24"},
                ],
                "static_routes": [
                    {"destination_cidr": "10.20.0.0/24", "next_hop_device_id": "dc-edge", "metric": 10},
                    {"destination_cidr": "10.20.20.0/24", "next_hop_device_id": "dc-leaf", "metric": 10},
                ],
            }},
            {"device_id": "dc-spine-b", "name": "Spine B", "device_type": "CORE_SWITCH", "ip_address": "10.20.2.2/24", "properties": {
                "interfaces": [
                    {"name": "Gi0-1", "ip_address": "10.20.2.2/24"},
                    {"name": "Gi0-10", "ip_address": "10.20.10.3/24"},
                ],
                "static_routes": [
                    {"destination_cidr": "10.20.0.0/24", "next_hop_device_id": "dc-edge", "metric": 10},
                    {"destination_cidr": "10.20.20.0/24", "next_hop_device_id": "dc-leaf", "metric": 10},
                ],
            }},
            {"device_id": "dc-app", "name": "Application Server", "device_type": "SERVER", "ip_address": "10.20.10.10/24", "properties": {"ip_configuration": {"default_gateway": "10.20.10.1"}}},
            {"device_id": "dc-db", "name": "Database Server", "device_type": "SERVER", "ip_address": "10.20.20.10/24", "properties": {"ip_configuration": {"default_gateway": "10.20.20.1"}}},
            {"device_id": "dc-leaf", "name": "Server Leaf", "device_type": "L3_SWITCH", "ip_address": "10.20.10.1/24", "properties": {
                "interfaces": [
                    {"name": "Vlan10", "ip_address": "10.20.10.1/24"},
                    {"name": "Vlan20", "ip_address": "10.20.20.1/24"},
                ],
                "static_routes": [
                    {"destination_cidr": "10.20.0.0/24", "next_hop_device_id": "dc-spine-a", "metric": 10},
                ],
            }},
        ],
        "links": [
            {"source": "dc-client", "target": "dc-edge"},
            {"source": "dc-edge", "target": "dc-spine-a"},
            {"source": "dc-edge", "target": "dc-spine-b"},
            {"source": "dc-spine-a", "target": "dc-leaf"},
            {"source": "dc-spine-b", "target": "dc-leaf"},
            {"source": "dc-leaf", "target": "dc-app"},
            {"source": "dc-leaf", "target": "dc-db"},
        ],
    },
    "hospital-network": {
        "name": "Hospital Network",
        "network_type": "Healthcare Clinical & Admin",
        "description": "Redundant hospital core connecting clinical workstations, medical devices, patient monitoring, pharmacy, EMR servers, and administration.",
        "devices": [
            {"device_id": "hosp-ws-doctor", "name": "Doctor Workstation", "device_type": "WORKSTATION", "ip_address": "10.30.10.10/24", "location": "Clinical Wing", "properties": {"ip_configuration": {"default_gateway": "10.30.10.1"}}},
            {"device_id": "hosp-ws-nurse", "name": "Nurse Station", "device_type": "WORKSTATION", "ip_address": "10.30.10.11/24", "location": "Clinical Wing", "properties": {"ip_configuration": {"default_gateway": "10.30.10.1"}}},
            {"device_id": "hosp-patient-mon", "name": "Patient Monitoring", "device_type": "IOT_DEVICE", "ip_address": "10.30.10.20/24", "location": "ICU Ward", "properties": {"ip_configuration": {"default_gateway": "10.30.10.1"}}},
            {"device_id": "hosp-med-imaging", "name": "Medical Imaging", "device_type": "IOT_DEVICE", "ip_address": "10.30.10.21/24", "location": "Radiology", "properties": {"ip_configuration": {"default_gateway": "10.30.10.1"}}},
            {"device_id": "hosp-dist-clinical", "name": "Clinical Dist Switch", "device_type": "DISTRIBUTION_SWITCH", "ip_address": "10.30.10.2/24", "location": "Clinical IDF"},
            {"device_id": "hosp-pharmacy", "name": "Pharmacy System", "device_type": "WORKSTATION", "ip_address": "10.30.20.10/24", "location": "Pharmacy", "properties": {"ip_configuration": {"default_gateway": "10.30.20.1"}}},
            {"device_id": "hosp-ws-admin", "name": "Admin Workstation", "device_type": "WORKSTATION", "ip_address": "10.30.20.11/24", "location": "Administration", "properties": {"ip_configuration": {"default_gateway": "10.30.20.1"}}},
            {"device_id": "hosp-dist-admin", "name": "Admin Dist Switch", "device_type": "DISTRIBUTION_SWITCH", "ip_address": "10.30.20.2/24", "location": "Admin IDF"},
            {"device_id": "hosp-core-a", "name": "Hospital Core A", "device_type": "CORE_ROUTER", "ip_address": "10.30.10.1/24", "location": "Primary MDF", "properties": {
                "interfaces": [
                    {"name": "Gi0-10", "ip_address": "10.30.10.1/24"},
                    {"name": "Gi0-20", "ip_address": "10.30.20.1/24"},
                    {"name": "Gi0-30", "ip_address": "10.30.30.1/24"},
                ],
                "static_routes": [
                    {"destination_cidr": "10.30.30.0/24", "next_hop_device_id": "hosp-srv-emr", "metric": 10},
                ],
            }},
            {"device_id": "hosp-core-b", "name": "Hospital Core B", "device_type": "CORE_ROUTER", "ip_address": "10.30.10.3/24", "location": "Backup MDF", "properties": {
                "interfaces": [
                    {"name": "Gi0-10", "ip_address": "10.30.10.3/24"},
                    {"name": "Gi0-20", "ip_address": "10.30.20.3/24"},
                    {"name": "Gi0-30", "ip_address": "10.30.30.3/24"},
                ],
                "static_routes": [
                    {"destination_cidr": "10.30.30.0/24", "next_hop_device_id": "hosp-srv-emr", "metric": 10},
                ],
            }},
            {"device_id": "hosp-srv-emr", "name": "Hospital EMR Server", "device_type": "DATABASE_SERVER", "ip_address": "10.30.30.10/24", "location": "Hospital DC", "properties": {"ip_configuration": {"default_gateway": "10.30.30.1"}}},
        ],
        "links": [
            {"source": "hosp-ws-doctor", "target": "hosp-dist-clinical", "weight": 1, "bandwidth": "1000Mbps"},
            {"source": "hosp-ws-nurse", "target": "hosp-dist-clinical", "weight": 1, "bandwidth": "1000Mbps"},
            {"source": "hosp-patient-mon", "target": "hosp-dist-clinical", "weight": 1, "bandwidth": "1000Mbps"},
            {"source": "hosp-med-imaging", "target": "hosp-dist-clinical", "weight": 1, "bandwidth": "1000Mbps"},
            {"source": "hosp-pharmacy", "target": "hosp-dist-admin", "weight": 1, "bandwidth": "1000Mbps"},
            {"source": "hosp-ws-admin", "target": "hosp-dist-admin", "weight": 1, "bandwidth": "1000Mbps"},
            {"source": "hosp-dist-clinical", "target": "hosp-core-a", "weight": 1, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "hosp-dist-clinical", "target": "hosp-core-b", "weight": 10, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "hosp-dist-admin", "target": "hosp-core-a", "weight": 1, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "hosp-dist-admin", "target": "hosp-core-b", "weight": 10, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "hosp-core-a", "target": "hosp-core-b", "weight": 1, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "hosp-core-a", "target": "hosp-srv-emr", "weight": 1, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "hosp-core-b", "target": "hosp-srv-emr", "weight": 10, "bandwidth": "10Gbps", "connection_type": "FIBER"},
        ],
    },
    "banking-network": {
        "name": "Banking Network",
        "network_type": "Financial Core & Branch",
        "description": "Fault-tolerant banking network with branch ATMs, firewall perimeter, dual core routers, transaction engine, and database servers.",
        "devices": [
            {"device_id": "bank-atm-01", "name": "ATM Terminal 01", "device_type": "HOST", "ip_address": "10.40.10.10/24", "location": "Branch 01", "properties": {"ip_configuration": {"default_gateway": "10.40.10.1"}}},
            {"device_id": "bank-teller-ws", "name": "Teller Workstation", "device_type": "WORKSTATION", "ip_address": "10.40.10.11/24", "location": "Branch 01", "properties": {"ip_configuration": {"default_gateway": "10.40.10.1"}}},
            {"device_id": "bank-branch-sw", "name": "Branch Switch", "device_type": "SWITCH", "ip_address": "10.40.10.2/24", "location": "Branch 01"},
            {"device_id": "bank-branch-rtr", "name": "Branch Router", "device_type": "ROUTER", "ip_address": "10.40.10.1/24", "location": "Branch 01", "properties": {
                "interfaces": [
                    {"name": "LAN", "ip_address": "10.40.10.1/24"},
                    {"name": "WAN-A", "ip_address": "10.40.1.1/30"},
                    {"name": "WAN-B", "ip_address": "10.40.2.1/30"},
                ],
                "static_routes": [
                    {"destination_cidr": "10.40.20.0/24", "next_hop_device_id": "bank-core-a", "metric": 10},
                    {"destination_cidr": "10.40.20.0/24", "next_hop_device_id": "bank-core-b", "metric": 20},
                ],
            }},
            {"device_id": "bank-fw", "name": "Perimeter Firewall", "device_type": "FIREWALL", "ip_address": "10.40.1.254/24", "location": "DMZ"},
            {"device_id": "bank-core-a", "name": "Banking Core A", "device_type": "CORE_ROUTER", "ip_address": "10.40.20.1/24", "location": "HQ Primary", "properties": {
                "interfaces": [
                    {"name": "WAN", "ip_address": "10.40.1.2/30"},
                    {"name": "SRV", "ip_address": "10.40.20.1/24"},
                ],
                "static_routes": [
                    {"destination_cidr": "10.40.10.0/24", "next_hop_device_id": "bank-branch-rtr", "metric": 10},
                ],
            }},
            {"device_id": "bank-core-b", "name": "Banking Core B", "device_type": "CORE_ROUTER", "ip_address": "10.40.20.2/24", "location": "HQ Backup", "properties": {
                "interfaces": [
                    {"name": "WAN", "ip_address": "10.40.2.2/30"},
                    {"name": "SRV", "ip_address": "10.40.20.2/24"},
                ],
                "static_routes": [
                    {"destination_cidr": "10.40.10.0/24", "next_hop_device_id": "bank-branch-rtr", "metric": 10},
                ],
            }},
            {"device_id": "bank-srv-core", "name": "Banking Core Server", "device_type": "SERVER", "ip_address": "10.40.20.10/24", "location": "HQ Vault DC", "properties": {"ip_configuration": {"default_gateway": "10.40.20.1"}}},
            {"device_id": "bank-srv-tx", "name": "Transaction Server", "device_type": "APPLICATION_SERVER", "ip_address": "10.40.20.11/24", "location": "HQ Vault DC", "properties": {"ip_configuration": {"default_gateway": "10.40.20.1"}}},
            {"device_id": "bank-srv-db", "name": "Banking DB Server", "device_type": "DATABASE_SERVER", "ip_address": "10.40.20.12/24", "location": "HQ Vault DC", "properties": {"ip_configuration": {"default_gateway": "10.40.20.1"}}},
        ],
        "links": [
            {"source": "bank-atm-01", "target": "bank-branch-sw", "weight": 1, "bandwidth": "100Mbps"},
            {"source": "bank-teller-ws", "target": "bank-branch-sw", "weight": 1, "bandwidth": "1000Mbps"},
            {"source": "bank-branch-sw", "target": "bank-branch-rtr", "weight": 1, "bandwidth": "1000Mbps"},
            {"source": "bank-branch-rtr", "target": "bank-fw", "weight": 1, "bandwidth": "1000Mbps", "connection_type": "FIBER"},
            {"source": "bank-fw", "target": "bank-core-a", "weight": 1, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "bank-branch-rtr", "target": "bank-core-b", "weight": 10, "bandwidth": "1000Mbps", "connection_type": "FIBER"},
            {"source": "bank-core-a", "target": "bank-core-b", "weight": 1, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "bank-core-a", "target": "bank-srv-core", "weight": 1, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "bank-core-a", "target": "bank-srv-tx", "weight": 1, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "bank-core-a", "target": "bank-srv-db", "weight": 1, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "bank-core-b", "target": "bank-srv-core", "weight": 10, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "bank-core-b", "target": "bank-srv-tx", "weight": 10, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "bank-core-b", "target": "bank-srv-db", "weight": 10, "bandwidth": "10Gbps", "connection_type": "FIBER"},
        ],
    },
    "smart-city": {
        "name": "Smart City Network",
        "network_type": "Municipal IoT & Transit",
        "description": "Smart city infrastructure uniting traffic lights, CCTV, environmental sensors, IoT gateways, public Wi-Fi, emergency dispatch, and central control.",
        "devices": [
            {"device_id": "city-traffic-light", "name": "Smart Traffic Light", "device_type": "IOT_DEVICE", "ip_address": "10.50.10.10/24", "location": "Sector 4 Junction", "properties": {"ip_configuration": {"default_gateway": "10.50.10.1"}}},
            {"device_id": "city-cctv-01", "name": "CCTV Surveillance Cam", "device_type": "CAMERA", "ip_address": "10.50.10.11/24", "location": "Sector 4 Junction", "properties": {"ip_configuration": {"default_gateway": "10.50.10.1"}}},
            {"device_id": "city-env-sensor", "name": "Environmental Sensor", "device_type": "IOT_DEVICE", "ip_address": "10.50.10.12/24", "location": "Central Park", "properties": {"ip_configuration": {"default_gateway": "10.50.10.1"}}},
            {"device_id": "city-wifi-ap", "name": "Public Wi-Fi AP", "device_type": "ACCESS_POINT", "ip_address": "10.50.10.2/24", "location": "Civic Plaza"},
            {"device_id": "city-iot-gw", "name": "IoT Edge Gateway", "device_type": "ROUTER", "ip_address": "10.50.10.1/24", "location": "Metro Hub", "properties": {
                "interfaces": [
                    {"name": "Field", "ip_address": "10.50.10.1/24"},
                    {"name": "Backhaul-A", "ip_address": "10.50.1.1/30"},
                    {"name": "Backhaul-B", "ip_address": "10.50.2.1/30"},
                ],
                "static_routes": [
                    {"destination_cidr": "10.50.20.0/24", "next_hop_device_id": "city-core-a", "metric": 10},
                    {"destination_cidr": "10.50.20.0/24", "next_hop_device_id": "city-core-b", "metric": 20},
                ],
            }},
            {"device_id": "city-core-a", "name": "City Core Router A", "device_type": "CORE_ROUTER", "ip_address": "10.50.20.1/24", "location": "Operations Center", "properties": {
                "interfaces": [
                    {"name": "Uplink", "ip_address": "10.50.1.2/30"},
                    {"name": "Core", "ip_address": "10.50.20.1/24"},
                ],
                "static_routes": [
                    {"destination_cidr": "10.50.10.0/24", "next_hop_device_id": "city-iot-gw", "metric": 10},
                ],
            }},
            {"device_id": "city-core-b", "name": "City Core Router B", "device_type": "CORE_ROUTER", "ip_address": "10.50.20.2/24", "location": "Disaster Recovery", "properties": {
                "interfaces": [
                    {"name": "Uplink", "ip_address": "10.50.2.2/30"},
                    {"name": "Core", "ip_address": "10.50.20.2/24"},
                ],
                "static_routes": [
                    {"destination_cidr": "10.50.10.0/24", "next_hop_device_id": "city-iot-gw", "metric": 10},
                ],
            }},
            {"device_id": "city-ctrl-srv", "name": "Central Control Server", "device_type": "SERVER", "ip_address": "10.50.20.10/24", "location": "Operations Center", "properties": {"ip_configuration": {"default_gateway": "10.50.20.1"}}},
            {"device_id": "city-traffic-sys", "name": "Traffic Management", "device_type": "APPLICATION_SERVER", "ip_address": "10.50.20.11/24", "location": "Operations Center", "properties": {"ip_configuration": {"default_gateway": "10.50.20.1"}}},
            {"device_id": "city-emergency-ws", "name": "Emergency Dispatch", "device_type": "WORKSTATION", "ip_address": "10.50.20.12/24", "location": "Emergency Wing", "properties": {"ip_configuration": {"default_gateway": "10.50.20.1"}}},
        ],
        "links": [
            {"source": "city-traffic-light", "target": "city-iot-gw", "weight": 1, "bandwidth": "100Mbps"},
            {"source": "city-cctv-01", "target": "city-iot-gw", "weight": 1, "bandwidth": "1000Mbps"},
            {"source": "city-env-sensor", "target": "city-wifi-ap", "weight": 1, "bandwidth": "100Mbps", "connection_type": "WIRELESS"},
            {"source": "city-wifi-ap", "target": "city-iot-gw", "weight": 1, "bandwidth": "1000Mbps"},
            {"source": "city-iot-gw", "target": "city-core-a", "weight": 1, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "city-iot-gw", "target": "city-core-b", "weight": 10, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "city-core-a", "target": "city-core-b", "weight": 1, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "city-core-a", "target": "city-ctrl-srv", "weight": 1, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "city-core-a", "target": "city-traffic-sys", "weight": 1, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "city-core-a", "target": "city-emergency-ws", "weight": 1, "bandwidth": "1000Mbps"},
            {"source": "city-core-b", "target": "city-ctrl-srv", "weight": 10, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "city-core-b", "target": "city-traffic-sys", "weight": 10, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "city-core-b", "target": "city-emergency-ws", "weight": 10, "bandwidth": "1000Mbps"},
        ],
    },
    "industrial-network": {
        "name": "Industrial Network",
        "network_type": "ICS / SCADA Factory",
        "description": "Industrial automation network with PLCs, SCADA servers, monitoring workstations, industrial gateways, and redundant core routing.",
        "devices": [
            {"device_id": "ind-plc-01", "name": "PLC Controller 01", "device_type": "IOT_DEVICE", "ip_address": "10.60.10.10/24", "location": "Assembly Line A", "properties": {"ip_configuration": {"default_gateway": "10.60.10.1"}}},
            {"device_id": "ind-ctrl-sys", "name": "Robotic Control System", "device_type": "IOT_DEVICE", "ip_address": "10.60.10.11/24", "location": "Assembly Line A", "properties": {"ip_configuration": {"default_gateway": "10.60.10.1"}}},
            {"device_id": "ind-sw-floor", "name": "Factory Floor Switch", "device_type": "SWITCH", "ip_address": "10.60.10.2/24", "location": "Factory Floor"},
            {"device_id": "ind-gw-01", "name": "Industrial Gateway", "device_type": "ROUTER", "ip_address": "10.60.10.1/24", "location": "Plant Zone", "properties": {
                "interfaces": [
                    {"name": "OT-LAN", "ip_address": "10.60.10.1/24"},
                    {"name": "Core-A", "ip_address": "10.60.1.1/30"},
                    {"name": "Core-B", "ip_address": "10.60.2.1/30"},
                ],
                "static_routes": [
                    {"destination_cidr": "10.60.20.0/24", "next_hop_device_id": "ind-core-a", "metric": 10},
                    {"destination_cidr": "10.60.20.0/24", "next_hop_device_id": "ind-core-b", "metric": 20},
                ],
            }},
            {"device_id": "ind-core-a", "name": "Industrial Core A", "device_type": "CORE_ROUTER", "ip_address": "10.60.20.1/24", "location": "Control Room", "properties": {
                "interfaces": [
                    {"name": "OT-Link", "ip_address": "10.60.1.2/30"},
                    {"name": "SCADA-Net", "ip_address": "10.60.20.1/24"},
                ],
                "static_routes": [
                    {"destination_cidr": "10.60.10.0/24", "next_hop_device_id": "ind-gw-01", "metric": 10},
                ],
            }},
            {"device_id": "ind-core-b", "name": "Industrial Core B", "device_type": "CORE_ROUTER", "ip_address": "10.60.20.2/24", "location": "Backup Control", "properties": {
                "interfaces": [
                    {"name": "OT-Link", "ip_address": "10.60.2.2/30"},
                    {"name": "SCADA-Net", "ip_address": "10.60.20.2/24"},
                ],
                "static_routes": [
                    {"destination_cidr": "10.60.10.0/24", "next_hop_device_id": "ind-gw-01", "metric": 10},
                ],
            }},
            {"device_id": "ind-sw-control", "name": "Control Room Switch", "device_type": "SWITCH", "ip_address": "10.60.20.3/24", "location": "Control Room"},
            {"device_id": "ind-scada-srv", "name": "SCADA Master Server", "device_type": "SERVER", "ip_address": "10.60.20.10/24", "location": "Control Room", "properties": {"ip_configuration": {"default_gateway": "10.60.20.1"}}},
            {"device_id": "ind-mon-ws", "name": "Monitoring Workstation", "device_type": "WORKSTATION", "ip_address": "10.60.20.11/24", "location": "Control Room", "properties": {"ip_configuration": {"default_gateway": "10.60.20.1"}}},
        ],
        "links": [
            {"source": "ind-plc-01", "target": "ind-sw-floor", "weight": 1, "bandwidth": "100Mbps"},
            {"source": "ind-ctrl-sys", "target": "ind-sw-floor", "weight": 1, "bandwidth": "1000Mbps"},
            {"source": "ind-sw-floor", "target": "ind-gw-01", "weight": 1, "bandwidth": "1000Mbps"},
            {"source": "ind-gw-01", "target": "ind-core-a", "weight": 1, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "ind-gw-01", "target": "ind-core-b", "weight": 10, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "ind-core-a", "target": "ind-core-b", "weight": 1, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "ind-core-a", "target": "ind-sw-control", "weight": 1, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "ind-core-b", "target": "ind-sw-control", "weight": 10, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "ind-sw-control", "target": "ind-scada-srv", "weight": 1, "bandwidth": "1000Mbps"},
            {"source": "ind-sw-control", "target": "ind-mon-ws", "weight": 1, "bandwidth": "1000Mbps"},
        ],
    },
    "airport-network": {
        "name": "Airport Network",
        "network_type": "Aviation Terminal & Ops",
        "description": "Redundant airport operations network linking check-in desks, baggage handling, passenger Wi-Fi, security monitoring, flight info, and backup servers.",
        "devices": [
            {"device_id": "air-ws-checkin", "name": "Check-in Workstation", "device_type": "WORKSTATION", "ip_address": "10.70.10.10/24", "location": "Terminal 1", "properties": {"ip_configuration": {"default_gateway": "10.70.10.1"}}},
            {"device_id": "air-baggage-sys", "name": "Baggage Management", "device_type": "IOT_DEVICE", "ip_address": "10.70.10.11/24", "location": "Terminal 1", "properties": {"ip_configuration": {"default_gateway": "10.70.10.1"}}},
            {"device_id": "air-sw-t1", "name": "Terminal 1 Switch", "device_type": "SWITCH", "ip_address": "10.70.10.2/24", "location": "Terminal 1"},
            {"device_id": "air-wifi-ap", "name": "Airport Public Wi-Fi", "device_type": "ACCESS_POINT", "ip_address": "10.70.20.2/24", "location": "Terminal 2"},
            {"device_id": "air-sec-mon", "name": "Security Monitoring", "device_type": "CAMERA", "ip_address": "10.70.20.10/24", "location": "Terminal 2", "properties": {"ip_configuration": {"default_gateway": "10.70.20.1"}}},
            {"device_id": "air-sw-t2", "name": "Terminal 2 Switch", "device_type": "SWITCH", "ip_address": "10.70.20.3/24", "location": "Terminal 2"},
            {"device_id": "air-core-a", "name": "Airport Core A", "device_type": "CORE_ROUTER", "ip_address": "10.70.10.1/24", "location": "Main Tower DC", "properties": {
                "interfaces": [
                    {"name": "Gi0-10", "ip_address": "10.70.10.1/24"},
                    {"name": "Gi0-20", "ip_address": "10.70.20.1/24"},
                    {"name": "Gi0-30", "ip_address": "10.70.30.1/24"},
                ],
                "static_routes": [
                    {"destination_cidr": "10.70.30.0/24", "next_hop_device_id": "air-srv-fids", "metric": 10},
                ],
            }},
            {"device_id": "air-core-b", "name": "Airport Core B", "device_type": "CORE_ROUTER", "ip_address": "10.70.10.3/24", "location": "Backup Tower DC", "properties": {
                "interfaces": [
                    {"name": "Gi0-10", "ip_address": "10.70.10.3/24"},
                    {"name": "Gi0-20", "ip_address": "10.70.20.4/24"},
                    {"name": "Gi0-30", "ip_address": "10.70.30.3/24"},
                ],
                "static_routes": [
                    {"destination_cidr": "10.70.30.0/24", "next_hop_device_id": "air-srv-fids", "metric": 10},
                ],
            }},
            {"device_id": "air-srv-fids", "name": "Flight Info Server", "device_type": "SERVER", "ip_address": "10.70.30.10/24", "location": "Main Tower DC", "properties": {"ip_configuration": {"default_gateway": "10.70.30.1"}}},
            {"device_id": "air-srv-backup", "name": "Airport Backup Server", "device_type": "SERVER", "ip_address": "10.70.30.11/24", "location": "Backup Tower DC", "properties": {"ip_configuration": {"default_gateway": "10.70.30.1"}}},
        ],
        "links": [
            {"source": "air-ws-checkin", "target": "air-sw-t1", "weight": 1, "bandwidth": "1000Mbps"},
            {"source": "air-baggage-sys", "target": "air-sw-t1", "weight": 1, "bandwidth": "1000Mbps"},
            {"source": "air-wifi-ap", "target": "air-sw-t2", "weight": 1, "bandwidth": "1000Mbps"},
            {"source": "air-sec-mon", "target": "air-sw-t2", "weight": 1, "bandwidth": "1000Mbps"},
            {"source": "air-sw-t1", "target": "air-core-a", "weight": 1, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "air-sw-t1", "target": "air-core-b", "weight": 10, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "air-sw-t2", "target": "air-core-a", "weight": 1, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "air-sw-t2", "target": "air-core-b", "weight": 10, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "air-core-a", "target": "air-core-b", "weight": 1, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "air-core-a", "target": "air-srv-fids", "weight": 1, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "air-core-a", "target": "air-srv-backup", "weight": 1, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "air-core-b", "target": "air-srv-fids", "weight": 10, "bandwidth": "10Gbps", "connection_type": "FIBER"},
            {"source": "air-core-b", "target": "air-srv-backup", "weight": 10, "bandwidth": "10Gbps", "connection_type": "FIBER"},
        ],
    },
}
