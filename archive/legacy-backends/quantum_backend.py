from flask import Flask, request, jsonify
from flask_cors import CORS
import numpy as np
from qiskit_aer.primitives import Sampler as AerSampler
from qiskit_algorithms import QAOA
from qiskit_algorithms.optimizers import COBYLA
from qiskit_optimization.applications import Tsp
from qiskit_optimization.converters import QuadraticProgramToQubo
import networkx as nx

app = Flask(__name__)
CORS(app)

def calculate_distances(locations):
    n = len(locations)
    distances = np.zeros((n, n))
    for i in range(n):
        for j in range(i + 1, n):
            lat1, lon1 = locations[i]['lat'], locations[i]['lng']
            lat2, lon2 = locations[j]['lat'], locations[j]['lng']
            # Haversine formula for distance
            R = 6371  # Earth's radius in km
            dlat = np.radians(lat2 - lat1)
            dlon = np.radians(lon2 - lon1)
            a = np.sin(dlat/2)**2 + np.cos(np.radians(lat1)) * np.cos(np.radians(lat2)) * np.sin(dlon/2)**2
            c = 2 * np.arctan2(np.sqrt(a), np.sqrt(1-a))
            dist = R * c
            distances[i, j] = dist
            distances[j, i] = dist
    return distances

def classical_nearest_neighbor(distances):
    n = len(distances)
    path = [0]
    visited = {0}
    current_node = 0
    while len(path) < n:
        next_node = np.argmin([distances[current_node][j] if j not in visited else np.inf for j in range(n)])
        path.append(next_node)
        visited.add(next_node)
        current_node = next_node
    path.append(0) # Return to start
    return path

def solve_tsp_qaoa(distances, shots=1024):
    n = len(distances)
    # Create TSP instance directly from the distance matrix
    tsp = Tsp(distances)
    qp = tsp.to_quadratic_program()
    
    # Convert to QUBO to remove constraints
    converter = QuadraticProgramToQubo()
    qubo = converter.convert(qp)
    
    # V2 Primitives API: Use a Sampler instance directly. No QuantumInstance.
    sampler = AerSampler(run_options={"shots": shots, "seed": 42})
    qaoa_mes = QAOA(sampler=sampler, optimizer=COBYLA(), reps=2)
    result = qaoa_mes.compute_minimum_eigenvalue(qubo.to_ising()[0])
    
    # Convert back to original problem solution
    solution = tsp.sample_most_likely(result.eigenstate)
    return solution

def calculate_route_stats(route, locations, distances):
    total_distance = sum(distances[route[i]][route[i+1]] for i in range(len(route)-1))
    avg_speed = 50  # km/h
    duration = (total_distance / avg_speed) * 60  # minutes
    
    route_points = [locations[i] for i in route]
    return route_points, total_distance, duration

@app.route('/quantum_route', methods=['POST'])
def quantum_route_endpoint():
    try:
        data = request.json
        locations = data['locations']
        mode = data.get('mode', 'quantum')
        traffic = data.get('traffic', True)
        
        distances = calculate_distances(locations)
        
        if mode == 'classical':
            route_indices = classical_nearest_neighbor(distances)
        else:
            route_indices = solve_tsp_qaoa(distances, shots=2048 if mode == 'superposition' else 1024)
        
        route_points, distance, duration = calculate_route_stats(route_indices, locations, distances)
        
        if traffic:
            duration *= 1.25

        classical_route = classical_nearest_neighbor(distances)
        _, classical_dist, _ = calculate_route_stats(classical_route, locations, distances)
        optimization = 100 * (1 - distance / classical_dist) if classical_dist > 0 else 0
        
        return jsonify({
            'success': True,
            'route': route_points,
            'distance': distance,
            'duration': duration,
            'optimization': round(optimization, 1),
            'mode': mode
        })
        
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

if __name__ == '__main__':
    app.run(port=5000, debug=True)
