"""
Quantum Path Planning for Delivery Vehicles (AQVH919)
AMARAVATI QUANTUM VALLEY HACKATHON 2025
"""

import numpy as np
import matplotlib.pyplot as plt
from qiskit import QuantumCircuit
from qiskit_aer.primitives import Sampler as AerSampler
from qiskit_algorithms import QAOA
from qiskit_algorithms.optimizers import COBYLA
import networkx as nx
import folium

def create_test_problem():
    """Create a simple 4-location delivery problem"""
    locations = {
        'Depot': (0, 0),
        'Customer_A': (3, 4),
        'Customer_B': (6, 1), 
        'Customer_C': (2, 7)
    }
    
    # Calculate distance matrix
    n = len(locations)
    distances = np.zeros((n, n))
    loc_list = list(locations.values())
    
    for i in range(n):
        for j in range(n):
            if i != j:
                x1, y1 = loc_list[i]
                x2, y2 = loc_list[j]
                distances[i][j] = np.sqrt((x2-x1)**2 + (y2-y1)**2)
    
    return locations, distances

def visualize_problem(locations):
    """Visualize the delivery locations"""
    plt.figure(figsize=(10, 8))
    
    for i, (name, (x, y)) in enumerate(locations.items()):
        color = 'red' if name == 'Depot' else 'blue'
        marker = 's' if name == 'Depot' else 'o'
        plt.scatter(x, y, c=color, s=200, marker=marker)
        plt.annotate(name, (x, y), xytext=(5, 5), textcoords='offset points', fontsize=12)
    
    plt.title('🚚 Quantum Path Planning: Delivery Locations', fontsize=16)
    plt.xlabel('X Coordinate')
    plt.ylabel('Y Coordinate')
    plt.grid(True, alpha=0.3)
    plt.legend(['Depot', 'Customers'])
    plt.savefig('delivery_locations.png')
    print("Plot saved to delivery_locations.png")
    # plt.show()

def classical_nearest_neighbor(distances):
    """Simple classical solution for comparison"""
    n = len(distances)
    unvisited = set(range(1, n))  # Start from depot (0)
    current = 0
    route = [0]
    total_distance = 0
    
    while unvisited:
        nearest = min(unvisited, key=lambda x: distances[current][x])
        total_distance += distances[current][nearest]
        route.append(nearest)
        current = nearest
        unvisited.remove(nearest)
    
    # Return to depot
    total_distance += distances[current][0]
    route.append(0)
    
    return route, total_distance

def quantum_random_approach(distances):
    """Placeholder for quantum algorithm - will implement QAOA next"""
    print("🔬 Quantum Algorithm: Initializing QAOA...")
    
    # For now, create a simple quantum circuit for demonstration
    n_qubits = 4
    qc = QuantumCircuit(n_qubits, n_qubits)
    
    # Add superposition
    for i in range(n_qubits):
        qc.h(i)
    
    # Add some entanglement
    for i in range(n_qubits-1):
        qc.cx(i, i+1)
    
    # Measure
    qc.measure_all()
    
    # Execute
    sampler = AerSampler()
    job = sampler.run(qc, shots=1000)
    result = job.result()
    counts = result.quasi_dists[0].binary_probabilities()
    
    print(f"✅ Quantum Circuit executed. Sample results: {dict(list(counts.items())[:3])}")
    
    # Return classical solution for now (will implement real QAOA next)
    return classical_nearest_neighbor(distances)

def create_interactive_map(locations, route=None, filename="delivery_route.html"):
    """Create an interactive map with Folium"""
    # Calculate center of the map
    avg_lat = sum(loc[0] for loc in locations.values()) / len(locations)
    avg_lon = sum(loc[1] for loc in locations.values()) / len(locations)
    
    m = folium.Map(location=[avg_lat, avg_lon], zoom_start=13)
    
    # Add markers for locations
    for name, (lat, lon) in locations.items():
        color = 'red' if name == 'Depot' else 'blue'
        icon = 'info-sign' if name != 'Depot' else 'home'
        folium.Marker([lat, lon], popup=name, icon=folium.Icon(color=color, icon=icon)).add_to(m)
        
    # Add route polyline
    if route:
        route_points = [locations[loc] for loc in route]
        folium.PolyLine(route_points, color="green", weight=2.5, opacity=1).add_to(m)
        
    m.save(filename)
    print(f"🗺️ Interactive map saved to {filename}")

def main():
    """Main execution function"""
    print("🚀 QUANTUM PATH PLANNING FOR DELIVERY VEHICLES")
    print("=" * 50)
    
    # Create test problem
    print("📍 Creating delivery problem...")
    locations, distances = create_test_problem()
    
    print(f"✅ Problem created with {len(locations)} locations:")
    for name, coords in locations.items():
        print(f"   {name}: {coords}")
    
    # Visualize
    print("\n📊 Visualizing locations...")
    visualize_problem(locations)
    
    # Classical solution
    print("\n🖥️  Running classical algorithm...")
    classical_route, classical_cost = classical_nearest_neighbor(distances)
    print(f"✅ Classical solution: Route {classical_route}, Cost: {classical_cost:.2f}")
    
    # Quantum approach
    print("\n🔬 Running quantum approach...")
    quantum_route, quantum_cost = quantum_random_approach(distances)
    print(f"✅ Quantum solution: Route {quantum_route}, Cost: {quantum_cost:.2f}")
    
    # Compare results
    print("\n📊 RESULTS COMPARISON:")
    print(f"Classical Cost: {classical_cost:.2f}")
    print(f"Quantum Cost:   {quantum_cost:.2f}")
    improvement = ((classical_cost - quantum_cost) / classical_cost) * 100
    print(f"Improvement:    {improvement:.1f}%")
    
    print("\n🎉 Project Phase 1 Complete!")
    print("Next: Implement full QAOA algorithm")

if __name__ == "__main__":
    # 1. Create the problem
    locations, distances = create_test_problem()
    print("📍 Delivery Locations:")
    for name, coords in locations.items():
        print(f"  - {name}: {coords}")
    print("\n")

    # 2. Visualize the problem
    visualize_problem(locations)

    # 3. Solve with a classical algorithm
    print("🚚 Solving with classical Nearest Neighbor algorithm...")
    classical_route, classical_distance = classical_nearest_neighbor(distances)
    loc_names = list(locations.keys())
    classical_route_names = [loc_names[i] for i in classical_route]
    print(f"  - Route: {' -> '.join(classical_route_names)}")
    print(f"  - Total Distance: {classical_distance:.2f}\n")

    # 4. Solve with a quantum approach
    quantum_random_approach(distances)

    # 5. Create interactive map
    create_interactive_map(locations, classical_route_names)
