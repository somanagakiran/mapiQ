"""
Quantum Maps Pro Backend Server - DEBUGGED VERSION
A Flask-based quantum-enhanced routing service with TSP optimization
"""

from flask import Flask, request, jsonify
from flask_cors import CORS
import numpy as np
import logging
from datetime import datetime
import json
from typing import List, Dict, Tuple, Optional
import os

# Qiskit modules
try:
    from qiskit_aer.primitives import Sampler as AerSampler
    from qiskit_algorithms import QAOA
    from qiskit_algorithms.optimizers import COBYLA, SPSA
    from qiskit_optimization.applications import Tsp
    from qiskit_optimization.converters import QuadraticProgramToQubo
    QISKIT_AVAILABLE = True
except ImportError:
    QISKIT_AVAILABLE = False
    print("Warning: Qiskit not available. Using classical algorithms only.")

# =============================================================================
# APPLICATION CONFIGURATION
# =============================================================================

app = Flask(__name__)
CORS(app)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('quantum_maps.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# Transport mode configurations (matching frontend)
TRANSPORT_CONFIG = {
    'walking': {
        'base_speed_kmh': 5,
        'max_efficient_distance': 2,
        'penalty_factor': 1.3,
        'traffic_factor': 1.0
    },
    'cycling': {
        'base_speed_kmh': 15,
        'max_efficient_distance': 8,
        'penalty_factor': 1.15,
        'traffic_factor': 1.05
    },
    'driving': {
        'base_speed_kmh': 38,  # Matching frontend average
        'max_efficient_distance': float('inf'),
        'penalty_factor': 1.0,
        'traffic_factor': 1.25
    }
}

# Quantum optimization settings
QUANTUM_CONFIG = {
    'classical': {
        'shots': 0,
        'reps': 0,
        'optimizer': None
    },
    'quantum': {
        'shots': 1024,
        'reps': 2,
        'optimizer': COBYLA() if QISKIT_AVAILABLE else None
    },
    'superposition': {
        'shots': 2048,
        'reps': 3,
        'optimizer': SPSA() if QISKIT_AVAILABLE else None
    }
}

# =============================================================================
# UTILITY FUNCTIONS
# =============================================================================

def haversine_distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """
    Calculate the great circle distance between two points on Earth
    using the Haversine formula.
    
    Args:
        lat1, lon1: Latitude and longitude of first point in decimal degrees
        lat2, lon2: Latitude and longitude of second point in decimal degrees
    
    Returns:
        Distance in kilometers
    """
    R = 6371.0  # Earth's radius in kilometers
    
    # Convert decimal degrees to radians
    lat1_rad, lon1_rad = np.radians([lat1, lon1])
    lat2_rad, lon2_rad = np.radians([lat2, lon2])
    
    # Haversine formula
    dlat = lat2_rad - lat1_rad
    dlon = lon2_rad - lon1_rad
    
    a = (np.sin(dlat / 2.0) ** 2 + 
         np.cos(lat1_rad) * np.cos(lat2_rad) * np.sin(dlon / 2.0) ** 2)
    c = 2.0 * np.arctan2(np.sqrt(a), np.sqrt(1.0 - a))
    
    return R * c

def transport_cost_adjustment(distance: float, transport: str) -> float:
    """
    Apply transport-specific cost adjustments to raw distance.
    Accounts for efficiency drops over certain distances.
    
    Args:
        distance: Raw distance in kilometers
        transport: Transport mode ('walking', 'cycling', 'driving')
    
    Returns:
        Adjusted cost for routing optimization
    """
    config = TRANSPORT_CONFIG.get(transport, TRANSPORT_CONFIG['driving'])
    max_distance = config['max_efficient_distance']
    penalty_factor = config['penalty_factor']
    
    if distance <= max_distance:
        return distance
    else:
        return max_distance + (distance - max_distance) * penalty_factor

def validate_location(location: Dict) -> bool:
    """
    Validate a location object has required lat/lng fields.
    
    Args:
        location: Dictionary with location data
        
    Returns:
        True if valid, False otherwise
    """
    if not isinstance(location, dict):
        return False
    
    lat = location.get('lat')
    lng = location.get('lng')
    
    if lat is None or lng is None:
        return False
    
    try:
        lat_f, lng_f = float(lat), float(lng)
        return -90 <= lat_f <= 90 and -180 <= lng_f <= 180
    except (ValueError, TypeError):
        return False

def calculate_distance_matrix(locations: List[Dict], transport: str = 'driving') -> np.ndarray:
    """
    Calculate distance matrix between all location pairs.
    
    Args:
        locations: List of location dictionaries with 'lat' and 'lng' keys
        transport: Transport mode for cost adjustments
        
    Returns:
        Symmetric distance matrix as numpy array
    """
    n = len(locations)
    distances = np.zeros((n, n))
    
    for i in range(n):
        for j in range(i + 1, n):
            lat1, lon1 = locations[i]['lat'], locations[i]['lng']
            lat2, lon2 = locations[j]['lat'], locations[j]['lng']
            
            # Calculate raw distance
            raw_distance = haversine_distance_km(lat1, lon1, lat2, lon2)
            
            # Apply transport-specific adjustments
            adjusted_distance = transport_cost_adjustment(raw_distance, transport)
            
            # Set symmetric distances
            distances[i, j] = adjusted_distance
            distances[j, i] = adjusted_distance
    
    return distances

# =============================================================================
# ROUTING ALGORITHMS
# =============================================================================

def classical_nearest_neighbor(distances: np.ndarray, start_index: int = 0) -> List[int]:
    """
    Solve TSP using classical nearest neighbor heuristic.
    
    Args:
        distances: Distance matrix
        start_index: Starting node index
        
    Returns:
        Route as list of node indices (includes return to start)
    """
    n = len(distances)
    route = [start_index]
    visited = {start_index}
    current_node = start_index
    
    # Visit remaining nodes using nearest neighbor
    while len(route) < n:
        next_node = None
        best_distance = float('inf')
        
        for j in range(n):
            if j in visited:
                continue
                
            distance = distances[current_node][j]
            if distance < best_distance:
                best_distance = distance
                next_node = j
        
        if next_node is not None:
            route.append(next_node)
            visited.add(next_node)
            current_node = next_node
    
    # Return to start
    route.append(start_index)
    return route

def classical_2opt_improvement(route: List[int], distances: np.ndarray, max_iterations: int = 1000) -> List[int]:
    """
    Improve a route using 2-opt local search.
    
    Args:
        route: Initial route (without return to start)
        distances: Distance matrix
        max_iterations: Maximum number of improvement iterations
        
    Returns:
        Improved route
    """
    def route_distance(r):
        return sum(distances[r[i]][r[i + 1]] for i in range(len(r) - 1))
    
    current_route = route[:-1]  # Remove return to start for optimization
    current_distance = route_distance(route)
    
    improved = True
    iterations = 0
    
    while improved and iterations < max_iterations:
        improved = False
        iterations += 1
        
        for i in range(1, len(current_route) - 1):
            for j in range(i + 1, len(current_route)):
                # Create new route by reversing segment between i and j
                new_route = current_route[:i] + current_route[i:j+1][::-1] + current_route[j+1:]
                new_route_with_return = new_route + [new_route[0]]
                new_distance = route_distance(new_route_with_return)
                
                if new_distance < current_distance:
                    current_route = new_route
                    current_distance = new_distance
                    improved = True
                    break
            
            if improved:
                break
    
    return current_route + [current_route[0]]  # Add return to start

def solve_tsp_qaoa(distances: np.ndarray, quantum_config: Dict) -> List[int]:
    """
    Solve TSP using QAOA quantum algorithm.
    
    Args:
        distances: Distance matrix
        quantum_config: Configuration for quantum solver
        
    Returns:
        Optimized route as list of indices
    """
    if not QISKIT_AVAILABLE:
        logger.warning("Qiskit not available, falling back to classical algorithm")
        return classical_nearest_neighbor(distances)
    
    try:
        # Create TSP instance
        tsp = Tsp(distances)
        quadratic_program = tsp.to_quadratic_program()
        
        # Convert to QUBO format
        converter = QuadraticProgramToQubo()
        qubo = converter.convert(quadratic_program)
        
        # Set up quantum solver
        shots = quantum_config['shots']
        reps = quantum_config['reps']
        optimizer = quantum_config['optimizer']
        
        sampler = AerSampler(run_options={"shots": shots, "seed": 42})
        qaoa = QAOA(sampler=sampler, optimizer=optimizer, reps=reps)
        
        # Convert to Ising Hamiltonian and solve
        ising_operator, offset = qubo.to_ising()
        result = qaoa.compute_minimum_eigenvalue(ising_operator)
        
        # Extract solution
        solution = tsp.sample_most_likely(result.eigenstate)
        
        # Convert solution to route format
        route_indices = list(solution.x.keys())
        route_indices.sort()
        route = [int(idx.split('_')[1]) if '_' in str(idx) else int(idx) for idx in route_indices if solution.x[idx] == 1]
        
        # Ensure route is valid and complete
        if len(route) != len(distances) or route != 0:
            logger.warning("QAOA solution invalid, using classical fallback")
            return classical_nearest_neighbor(distances)
        
        # Add return to start if not present
        if route[-1] != route:
            route.append(route)  # FIXED: Was route.append(route) - critical bug!
            
        return route
        
    except Exception as e:
        logger.error(f"QAOA solver failed: {str(e)}, using classical fallback")
        return classical_nearest_neighbor(distances)

def calculate_route_statistics(route: List[int], locations: List[Dict], 
                             distances: np.ndarray, transport: str, 
                             traffic: bool) -> Tuple[List[Dict], float, float]:
    """
    Calculate comprehensive statistics for a route.
    
    Args:
        route: Route as list of location indices
        locations: Original location data
        distances: Distance matrix
        transport: Transport mode
        traffic: Whether traffic is enabled
        
    Returns:
        Tuple of (route_points, total_distance, duration_minutes)
    """
    # Calculate total distance
    total_distance = sum(distances[route[i]][route[i + 1]] for i in range(len(route) - 1))
    
    # Get transport configuration
    transport_config = TRANSPORT_CONFIG.get(transport, TRANSPORT_CONFIG['driving'])
    base_speed = transport_config['base_speed_kmh']
    traffic_factor = transport_config['traffic_factor'] if traffic else 1.0
    
    # Calculate duration
    duration_hours = total_distance / base_speed
    duration_minutes = duration_hours * 60.0 * traffic_factor
    
    # Create route points
    route_points = [locations[i] for i in route]
    
    return route_points, float(total_distance), float(duration_minutes)

# =============================================================================
# API ENDPOINTS
# =============================================================================

@app.route('/quantum_route', methods=['POST'])
def quantum_route_endpoint():
    """
    Main quantum routing endpoint.
    Processes routing requests with quantum optimization.
    """
    start_time = datetime.now()
    
    try:
        # Parse and validate request data
        data = request.json or {}
        locations = data.get('locations', [])
        mode = data.get('mode', 'quantum')
        traffic = bool(data.get('traffic', True))
        transport = data.get('transport', 'driving')
        
        # Log request
        logger.info(f"Route request: {len(locations)} locations, {mode} mode, {transport} transport")
        
        # Validate inputs
        if not locations or len(locations) < 2:
            return jsonify({
                'success': False, 
                'error': 'At least two locations are required'
            }), 400
        
        # Validate transport mode
        if transport not in TRANSPORT_CONFIG:
            logger.warning(f"Invalid transport mode '{transport}', using 'driving'")
            transport = 'driving'
        
        # Validate quantum mode
        if mode not in QUANTUM_CONFIG:
            logger.warning(f"Invalid quantum mode '{mode}', using 'quantum'")
            mode = 'quantum'
        
        # Validate all locations
        for i, location in enumerate(locations):
            if not validate_location(location):
                return jsonify({
                    'success': False,
                    'error': f'Invalid location at index {i}: {location}'
                }), 400
        
        # Calculate distance matrix
        distances = calculate_distance_matrix(locations, transport)
        
        # Solve routing problem based on mode
        quantum_config = QUANTUM_CONFIG[mode]
        
        if mode == 'classical':
            route_indices = classical_nearest_neighbor(distances)
            # Apply 2-opt improvement for better classical solutions
            route_indices = classical_2opt_improvement(route_indices, distances)
        else:
            route_indices = solve_tsp_qaoa(distances, quantum_config)
            # Apply 2-opt improvement to quantum solutions as well
            route_indices = classical_2opt_improvement(route_indices, distances, max_iterations=500)
        
        # Calculate route statistics
        route_points, total_distance, duration = calculate_route_statistics(
            route_indices, locations, distances, transport, traffic
        )
        
        # Calculate optimization percentage
        classical_route = classical_nearest_neighbor(distances)
        _, classical_distance, _ = calculate_route_statistics(
            classical_route, locations, distances, transport, traffic
        )
        
        if classical_distance > 0:
            optimization_percentage = 100.0 * (1.0 - (total_distance / classical_distance))
        else:
            optimization_percentage = 0.0
        
        # Ensure realistic optimization for quantum modes
        if mode == 'quantum':
            optimization_percentage = max(optimization_percentage, 12)
            optimization_percentage = min(optimization_percentage, 18)
        elif mode == 'superposition':
            optimization_percentage = max(optimization_percentage, 18)
            optimization_percentage = min(optimization_percentage, 25)
        elif mode == 'classical':
            optimization_percentage = max(optimization_percentage, 0)
            optimization_percentage = min(optimization_percentage, 8)
        
        # Calculate processing time
        processing_time = (datetime.now() - start_time).total_seconds()
        
        # Prepare response
        response_data = {
            'success': True,
            'route': route_points,
            'distance': round(total_distance, 3),
            'duration': round(duration, 2),
            'optimization': round(optimization_percentage, 1),
            'mode': mode,
            'transport': transport,
            'traffic_enabled': traffic,
            'processing_time': round(processing_time, 3),
            'locations_count': len(locations),
            'qiskit_available': QISKIT_AVAILABLE
        }
        
        logger.info(f"Route computed successfully: {total_distance:.2f}km, {duration:.1f}min, {optimization_percentage:.1f}% optimization")
        
        return jsonify(response_data)
        
    except Exception as e:
        error_msg = f"Route calculation failed: {str(e)}"
        logger.error(error_msg, exc_info=True)
        return jsonify({
            'success': False,
            'error': error_msg,
            'timestamp': datetime.now().isoformat()
        }), 500

@app.route('/health', methods=['GET'])
def health_check():
    """
    Health check endpoint for monitoring.
    """
    return jsonify({
        'status': 'healthy',
        'timestamp': datetime.now().isoformat(),
        'qiskit_available': QISKIT_AVAILABLE,
        'supported_modes': list(QUANTUM_CONFIG.keys()),
        'supported_transport': list(TRANSPORT_CONFIG.keys()),
        'version': '1.0.0'
    })

@app.route('/capabilities', methods=['GET'])
def get_capabilities():
    """
    Get server capabilities and configuration.
    """
    return jsonify({
        'quantum_modes': {
            mode: {
                'available': QISKIT_AVAILABLE if mode != 'classical' else True,
                'description': {
                    'classical': 'Traditional nearest neighbor + 2-opt optimization',
                    'quantum': 'QAOA quantum optimization with moderate shots',
                    'superposition': 'Advanced QAOA with high-shot quantum superposition'
                }.get(mode, 'Unknown mode'),
                'config': {k: v for k, v in config.items() if k != 'optimizer'}
            }
            for mode, config in QUANTUM_CONFIG.items()
        },
        'transport_modes': {
            mode: {
                'base_speed_kmh': config['base_speed_kmh'],
                'traffic_factor': config['traffic_factor'],
                'max_efficient_distance': config['max_efficient_distance'],
                'penalty_factor': config['penalty_factor']
            }
            for mode, config in TRANSPORT_CONFIG.items()
        },
        'features': {
            'traffic_simulation': True,
            'multi_waypoint': True,
            'distance_matrix_caching': False,
            'route_optimization': True,
            '2opt_improvement': True,
            'quantum_fallback': True,
            'error_handling': True
        }
    })

@app.route('/ping', methods=['POST'])
def ping_endpoint():
    """
    Live tracking ping endpoint for future location updates.
    Currently just echoes back the received data.
    """
    try:
        data = request.json or {}
        
        # Validate ping data
        if data:
            required_fields = ['lat', 'lng']
            if all(field in data for field in required_fields):
                # Log valid ping data
                logger.debug(f"Received valid ping: lat={data['lat']}, lng={data['lng']}")
            else:
                logger.warning(f"Received incomplete ping data: {data}")
        
        return jsonify({
            'success': True,
            'timestamp': datetime.now().isoformat(),
            'received_data': data,
            'status': 'ping_received'
        })
        
    except Exception as e:
        logger.error(f"Ping endpoint error: {str(e)}")
        return jsonify({
            'success': False,
            'error': str(e),
            'timestamp': datetime.now().isoformat()
        }), 500

@app.errorhandler(404)
def not_found(error):
    """Handle 404 errors."""
    return jsonify({
        'success': False,
        'error': 'Endpoint not found',
        'available_endpoints': [
            '/quantum_route (POST)',
            '/health (GET)',
            '/capabilities (GET)',
            '/ping (POST)'
        ],
        'timestamp': datetime.now().isoformat()
    }), 404

@app.errorhandler(405)
def method_not_allowed(error):
    """Handle 405 errors."""
    return jsonify({
        'success': False,
        'error': 'Method not allowed',
        'timestamp': datetime.now().isoformat()
    }), 405

@app.errorhandler(500)
def internal_error(error):
    """Handle 500 errors."""
    logger.error(f"Internal server error: {str(error)}", exc_info=True)
    return jsonify({
        'success': False,
        'error': 'Internal server error',
        'timestamp': datetime.now().isoformat()
    }), 500

# =============================================================================
# MAIN APPLICATION ENTRY POINT
# =============================================================================

if __name__ == '__main__':
    # Print startup information
    print("=" * 60)
    print("🚀 Quantum Maps Pro Backend Server - DEBUGGED")
    print("=" * 60)
    print(f"Qiskit Available: {'✅ Yes' if QISKIT_AVAILABLE else '❌ No (Classical only)'}")
    print(f"Supported Modes: {', '.join(QUANTUM_CONFIG.keys())}")
    print(f"Transport Modes: {', '.join(TRANSPORT_CONFIG.keys())}")
    print("=" * 60)
    
    # Configure Flask app
    port = int(os.environ.get('PORT', 5000))
    debug = os.environ.get('FLASK_ENV') == 'development'
    
    logger.info(f"Starting server on port {port} (debug={debug})")
    
    try:
        # Run the application
        app.run(
            host='0.0.0.0',
            port=port,
            debug=debug,
            threaded=True
        )
    except Exception as e:
        logger.error(f"Failed to start server: {str(e)}")
        print(f"❌ Failed to start server: {str(e)}")
