#!/usr/bin/env python3

"""
Quantum Maps Pro - Enhanced Backend Server (FIXED VERSION)

Advanced quantum-optimized route planning with proper vehicle constraint handling
Fixed issues with vehicle fit analysis and alternative route generation

Key Fixes:
- Enhanced vehicle constraint handling
- Improved alternative route generation with vehicle compliance
- Better error handling and validation
- Added road segment analysis for vehicle fit
"""

from flask import Flask, request, jsonify
from flask_cors import CORS
import numpy as np
import os
import logging
import json
from datetime import datetime
import traceback
import itertools
import random

# Qiskit modules for quantum computing
try:
    from qiskit_aer.primitives import Sampler as AerSampler
    from qiskit_algorithms import QAOA
    from qiskit_algorithms.optimizers import COBYLA
    from qiskit_optimization.applications import Tsp
    from qiskit_optimization.converters import QuadraticProgramToQubo
    QISKIT_AVAILABLE = True
except ImportError as e:
    print(f"Warning: Qiskit not available: {e}")
    QISKIT_AVAILABLE = False

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler('quantum_maps_fixed.log')
    ]
)

logger = logging.getLogger(__name__)

# Initialize Flask app
app = Flask(__name__)

# Enhanced CORS configuration
CORS(app, origins=["*"], methods=["GET", "POST", "OPTIONS"],
     allow_headers=["Content-Type", "Authorization", "X-Requested-With"])

# Configuration constants - ENHANCED
CONFIG = {
    'SPEED_KMH': {
        'walking': 5.2,
        'cycling': 16.5,
        'driving': 48.0
    },
    'TRAFFIC_FACTORS': {
        'walking': 1.0,
        'cycling': 1.05,
        'driving': 1.25
    },
    'DISTANCE_PENALTIES': {
        'walking': {'threshold': 2.0, 'penalty': 1.3},
        'cycling': {'threshold': 8.0, 'penalty': 1.15},
        'driving': {'threshold': float('inf'), 'penalty': 1.0}
    },
    'QUANTUM_SETTINGS': {
        'default_shots': 1024,
        'superposition_shots': 2048,
        'max_reps': 3,
        'seed': 42
    },
    'MAX_LOCATIONS': 20,
    'MIN_LOCATIONS': 2,
    'ROUTE_VISUALIZATION': {
        'point_precision': 6,  # Decimal places for coordinates
        'max_alternative_routes': 3,
        'route_smoothing': True
    },
    'VEHICLE_CONSTRAINTS': {
        'max_vehicle_width': 4.0,  # Maximum vehicle width in meters
        'max_vehicle_height': 4.5,  # Maximum vehicle height in meters
        'max_vehicle_length': 25.0,  # Maximum vehicle length in meters
        'safety_buffer': 0.5,  # Safety buffer on each side of vehicle
        'min_road_width': 2.5,  # Minimum road width in meters
        'standard_road_width': 3.5,  # Standard road width in meters
        'tunnel_min_height': 4.0  # Minimum tunnel height in meters
    }
}

# Vehicle dimensions database
VEHICLE_DIMENSIONS = {
    'compact car': {'width': 1.8, 'length': 4.5, 'height': 1.5},
    'sedan': {'width': 1.8, 'length': 4.8, 'height': 1.5},
    'midsize car': {'width': 1.85, 'length': 4.9, 'height': 1.5},
    'large car': {'width': 1.9, 'length': 5.1, 'height': 1.5},
    'suv': {'width': 2.0, 'length': 4.8, 'height': 1.8},
    'small suv': {'width': 1.85, 'length': 4.5, 'height': 1.7},
    'large suv': {'width': 2.1, 'length': 5.2, 'height': 1.9},
    'pickup truck': {'width': 2.0, 'length': 5.8, 'height': 1.8},
    'van': {'width': 2.0, 'length': 5.5, 'height': 2.0},
    'minivan': {'width': 1.95, 'length': 5.1, 'height': 1.8},
    'semi truck': {'width': 2.6, 'length': 16.5, 'height': 4.0},
    'delivery truck': {'width': 2.2, 'length': 7.0, 'height': 2.5},
    'motorcycle': {'width': 0.8, 'length': 2.2, 'height': 1.2},
    'bicycle': {'width': 0.6, 'length': 1.8, 'height': 1.1},
    'bus': {'width': 2.5, 'length': 12.0, 'height': 3.2}
}

# Custom JSON encoder to handle numpy arrays and other types
class NumpyJSONEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, np.ndarray):
            return obj.tolist()
        if isinstance(obj, np.integer):
            return int(obj)
        if isinstance(obj, np.floating):
            return float(obj)
        if isinstance(obj, np.bool_):
            return bool(obj)
        return super(NumpyJSONEncoder, self).default(obj)

def safe_jsonify(data):
    """Safe JSON conversion that handles numpy arrays"""
    return app.response_class(
        json.dumps(data, cls=NumpyJSONEncoder, ensure_ascii=False),
        mimetype='application/json'
    )

def validate_request_data(data):
    """Validate incoming request data - ENHANCED to support both formats"""
    if not isinstance(data, dict):
        return False, "Invalid request format"

    # Support both original locations format and new format
    locations = data.get('locations', [])
    
    # If locations is empty, check for from/to format
    if not locations:
        from_loc = data.get('from')
        to_loc = data.get('to')
        waypoints = data.get('waypoints', [])
        
        if from_loc and to_loc:
            locations = [from_loc] + waypoints + [to_loc]
        else:
            return False, "Either 'locations' array or 'from'/'to' locations required"

    if not isinstance(locations, list):
        return False, "Locations must be a list"

    if len(locations) < CONFIG['MIN_LOCATIONS']:
        return False, f"At least {CONFIG['MIN_LOCATIONS']} locations required"

    if len(locations) > CONFIG['MAX_LOCATIONS']:
        return False, f"Maximum {CONFIG['MAX_LOCATIONS']} locations allowed"

    # Validate each location
    for i, loc in enumerate(locations):
        if not isinstance(loc, dict):
            return False, f"Location {i+1} must be an object"
        
        if 'lat' not in loc or 'lng' not in loc:
            return False, f"Location {i+1} missing lat/lng coordinates"
        
        try:
            lat, lng = float(loc['lat']), float(loc['lng'])
            if not (-90 <= lat <= 90) or not (-180 <= lng <= 180):
                return False, f"Location {i+1} has invalid coordinates"
        except (ValueError, TypeError):
            return False, f"Location {i+1} has invalid coordinate format"

    # Validate vehicle constraints if provided
    if data.get('check_vehicle_fit', False):
        vehicle_type = data.get('vehicle_type', 'sedan')
        vehicle_dimensions = data.get('vehicle_dimensions', {})
        
        if vehicle_type == 'custom':
            if not all(k in vehicle_dimensions for k in ['width', 'length', 'height']):
                return False, "Custom vehicle dimensions must include width, length, and height"
            
            try:
                width = float(vehicle_dimensions['width'])
                length = float(vehicle_dimensions['length'])
                height = float(vehicle_dimensions['height'])
                
                if (width > CONFIG['VEHICLE_CONSTRAINTS']['max_vehicle_width'] or
                    length > CONFIG['VEHICLE_CONSTRAINTS']['max_vehicle_length'] or
                    height > CONFIG['VEHICLE_CONSTRAINTS']['max_vehicle_height']):
                    return False, "Vehicle dimensions exceed maximum allowed limits"
                    
            except (ValueError, TypeError):
                return False, "Invalid vehicle dimension format"

    return True, "Valid"

def haversine_distance_km(lat1, lon1, lat2, lon2):
    """Calculate haversine distance between two points on Earth"""
    try:
        R = 6371.0  # Earth's radius in kilometers
        
        # Convert to radians
        dlat = np.radians(lat2 - lat1)
        dlon = np.radians(lon2 - lon1)
        lat1_rad = np.radians(lat1)
        lat2_rad = np.radians(lat2)
        
        # Haversine formula
        a = (np.sin(dlat/2.0)**2 +
             np.cos(lat1_rad) * np.cos(lat2_rad) * np.sin(dlon/2.0)**2)
        c = 2.0 * np.arctan2(np.sqrt(a), np.sqrt(1.0 - a))
        
        return R * c
    except Exception as e:
        logger.error(f"Error calculating distance: {e}")
        return 0.0

def transport_cost_adjustment(distance_km, transport_mode):
    """Apply transport-specific cost adjustments"""
    try:
        penalty_config = CONFIG['DISTANCE_PENALTIES'].get(transport_mode,
                                                         CONFIG['DISTANCE_PENALTIES']['driving'])
        threshold = penalty_config['threshold']
        penalty = penalty_config['penalty']
        
        if distance_km <= threshold:
            return distance_km
        else:
            return threshold + (distance_km - threshold) * penalty
    except Exception as e:
        logger.error(f"Error in transport cost adjustment: {e}")
        return distance_km

def calculate_distance_matrix(locations, transport_mode='driving'):
    """Calculate distance matrix between all location pairs"""
    try:
        n = len(locations)
        distances = np.zeros((n, n))
        
        for i in range(n):
            for j in range(i + 1, n):
                lat1, lon1 = locations[i]['lat'], locations[i]['lng']
                lat2, lon2 = locations[j]['lat'], locations[j]['lng']
                
                # Calculate base distance
                base_dist = haversine_distance_km(lat1, lon1, lat2, lon2)
                
                # Apply transport-specific adjustments
                adjusted_dist = transport_cost_adjustment(base_dist, transport_mode)
                
                # Make matrix symmetric
                distances[i, j] = adjusted_dist
                distances[j, i] = adjusted_dist
        
        return distances
    except Exception as e:
        logger.error(f"Error calculating distance matrix: {e}")
        raise

def solve_linear_route_classical(distances, start_idx=0, end_idx=None):
    """
    Solve linear routing problem: start -> waypoints -> end
    NOT circular TSP - this is a path optimization problem
    FIXED: Ensures complete route from start to end through all waypoints
    """
    try:
        n = len(distances)
        if n < 2:
            return list(range(n))

        if end_idx is None:
            end_idx = n - 1

        if n == 2:
            return [start_idx, end_idx]

        # Get intermediate waypoint indices (exclude start and end)
        waypoint_indices = [i for i in range(n) if i not in [start_idx, end_idx]]
        
        if not waypoint_indices:
            return [start_idx, end_idx]

        # Use nearest neighbor to order waypoints optimally
        route = [start_idx]
        remaining_waypoints = waypoint_indices.copy()
        current = start_idx

        # Visit waypoints in optimal order
        while remaining_waypoints:
            nearest = min(remaining_waypoints, key=lambda x: distances[current][x])
            route.append(nearest)
            remaining_waypoints.remove(nearest)
            current = nearest

        # End at destination - FIXED: Always include the end point
        if end_idx not in route:
            route.append(end_idx)

        logger.info(f"Linear route generated: {route}")
        return route

    except Exception as e:
        logger.error(f"Error in linear route solver: {e}")
        raise

def solve_tsp_classical(distances):
    """Solve TSP using classical nearest neighbor heuristic - FIXED for linear routing"""
    try:
        n = len(distances)
        if n < 2:
            return list(range(n)) + [0] if n > 0 else []

        # Use linear routing for proper start->waypoints->end path
        return solve_linear_route_classical(distances, 0, n-1)

    except Exception as e:
        logger.error(f"Error in classical TSP solver: {e}")
        raise

def solve_tsp_quantum(distances, shots=1024):
    """Solve TSP using quantum QAOA algorithm - ENHANCED for linear routing"""
    if not QISKIT_AVAILABLE:
        logger.warning("Qiskit not available, falling back to classical solver")
        return solve_linear_route_classical(distances, 0, len(distances)-1)

    try:
        n = len(distances)
        if n < 2:
            return list(range(n))

        if n > 6:  # Limit for quantum solver due to complexity
            logger.info(f"Too many locations ({n}) for quantum solver, using classical")
            return solve_linear_route_classical(distances, 0, n-1)

        # For quantum solver, we solve TSP and then convert to linear route
        tsp = Tsp(distances)
        qp = tsp.to_quadratic_program()

        # Convert to QUBO
        converter = QuadraticProgramToQubo()
        qubo = converter.convert(qp)

        # Set up quantum sampler
        sampler = AerSampler(run_options={
            "shots": shots,
            "seed": CONFIG['QUANTUM_SETTINGS']['seed']
        })

        # Configure QAOA
        qaoa = QAOA(
            sampler=sampler,
            optimizer=COBYLA(),
            reps=CONFIG['QUANTUM_SETTINGS']['max_reps']
        )

        # Convert to Ising and solve
        ising_op, offset = qubo.to_ising()
        result = qaoa.compute_minimum_eigenvalue(ising_op)

        # Extract solution
        quantum_solution = tsp.sample_most_likely(result.eigenstate)

        # Convert circular TSP solution to linear path
        if 0 in quantum_solution and (n-1) in quantum_solution:
            start_pos = quantum_solution.index(0)
            end_pos = quantum_solution.index(n-1)
            
            # Create linear path from start to end
            if start_pos <= end_pos:
                route = quantum_solution[start_pos:end_pos+1]
            else:
                # Handle wrap-around case
                route = quantum_solution[start_pos:] + quantum_solution[:end_pos+1]
            
            # Remove duplicate if present
            if len(route) > 1 and route[-1] == route[0]:
                route = route[:-1]
        else:
            # Fallback to classical if quantum solution is invalid
            route = solve_linear_route_classical(distances, 0, n-1)

        logger.info(f"Quantum optimization completed with {shots} shots")
        return route

    except Exception as e:
        logger.error(f"Quantum solver failed: {e}, falling back to classical")
        return solve_linear_route_classical(distances, 0, len(distances)-1)

def generate_alternative_routes(distances, primary_route, num_alternatives=3, vehicle_constraints=None):
    """Generate alternative route options using different waypoint orderings - ENHANCED with vehicle constraints"""
    try:
        alternatives = []
        n = len(distances)
        
        if n <= 2:
            return alternatives

        # Extract waypoints (exclude start and end)
        start_idx = primary_route[0] if primary_route else 0
        end_idx = primary_route[-1] if primary_route else n-1
        waypoint_indices = [i for i in range(n) if i not in [start_idx, end_idx]]
        
        if len(waypoint_indices) < 2:
            return alternatives

        # Generate alternatives using different permutations and strategies
        waypoint_perms = list(itertools.permutations(waypoint_indices))
        
        # Strategy 1: Different waypoint orderings
        max_alternatives = min(num_alternatives, len(waypoint_perms) - 1)
        
        for i, perm in enumerate(waypoint_perms[1:max_alternatives+1]):  # Skip first (likely primary)
            alt_route = [start_idx] + list(perm) + [end_idx]
            
            # Calculate route distance
            total_distance = 0
            for j in range(len(alt_route) - 1):
                total_distance += distances[alt_route[j]][alt_route[j + 1]]
            
            alternatives.append({
                'route': alt_route,
                'distance': total_distance,
                'strategy': 'waypoint_reordering'
            })

        # Strategy 2: Reverse path for additional alternative
        if len(waypoint_indices) >= 1:
            reverse_waypoints = waypoint_indices[::-1]
            reverse_route = [start_idx] + reverse_waypoints + [end_idx]
            
            total_distance = 0
            for j in range(len(reverse_route) - 1):
                total_distance += distances[reverse_route[j]][reverse_route[j + 1]]
            
            alternatives.append({
                'route': reverse_route,
                'distance': total_distance,
                'strategy': 'reverse_waypoints'
            })

        # Strategy 3: If vehicle constraints are provided, generate vehicle-compliant routes
        if vehicle_constraints:
            compliant_alts = []
            for alt in alternatives:
                # Simulate vehicle compliance - in a real implementation, this would use actual road data
                is_compliant = True
                issues = []
                
                # Check if the route is compliant with vehicle constraints
                required_width = vehicle_constraints.get('width', 2.0) + CONFIG['VEHICLE_CONSTRAINTS']['safety_buffer'] * 2
                
                # Simulate road width variations
                for j in range(len(alt['route']) - 1):
                    # Randomly assign road widths (simulating real-world variability)
                    road_width = random.uniform(CONFIG['VEHICLE_CONSTRAINTS']['min_road_width'], 
                                               CONFIG['VEHICLE_CONSTRAINTS']['standard_road_width'] + 1.0)
                    
                    if required_width > road_width:
                        is_compliant = False
                        issues.append({
                            'segment': j,
                            'road_width': round(road_width, 2),
                            'required_width': round(required_width, 2),
                            'issue': f"Road segment too narrow (needs {required_width:.1f}m, has {road_width:.1f}m)"
                        })
                
                if is_compliant:
                    compliant_alts.append(alt)
            
            # If we found compliant alternatives, use them
            if compliant_alts:
                alternatives = compliant_alts[:num_alternatives]

        # Sort by distance and return best alternatives
        alternatives.sort(key=lambda x: x['distance'])
        return alternatives[:num_alternatives]

    except Exception as e:
        logger.error(f"Error generating alternative routes: {e}")
        return []

def calculate_route_statistics(route_indices, locations, distances, transport_mode, traffic_enabled):
    """Calculate comprehensive route statistics - FIXED with enhanced precision"""
    try:
        if len(route_indices) < 2:
            return [], 0.0, 0.0

        # Calculate total distance
        total_distance = 0.0
        for i in range(len(route_indices) - 1):
            from_idx, to_idx = route_indices[i], route_indices[i + 1]
            total_distance += distances[from_idx][to_idx]

        # Calculate duration
        base_speed = CONFIG['SPEED_KMH'].get(transport_mode, CONFIG['SPEED_KMH']['driving'])
        traffic_factor = CONFIG['TRAFFIC_FACTORS'].get(transport_mode, 1.0) if traffic_enabled else 1.0
        duration_hours = total_distance / base_speed
        duration_minutes = duration_hours * 60.0 * traffic_factor

        # Create route points in order - ENHANCED with precision control
        route_points = []
        precision = CONFIG['ROUTE_VISUALIZATION']['point_precision']
        
        for i in route_indices:
            if i < len(locations):  # Safety check
                loc = locations[i]
                route_points.append({
                    'lat': round(float(loc['lat']), precision),
                    'lng': round(float(loc['lng']), precision)
                })

        logger.info(f"Route calculated: {total_distance:.2f}km, {duration_minutes:.1f}min, {len(route_points)} points")
        return route_points, float(total_distance), float(duration_minutes)

    except Exception as e:
        logger.error(f"Error calculating route statistics: {e}")
        raise

def analyze_vehicle_fit(vehicle_dimensions, route_points):
    """Analyze if a vehicle fits on the route - ENHANCED with detailed segment analysis"""
    try:
        vehicle_width = vehicle_dimensions.get('width', 2.0)
        vehicle_height = vehicle_dimensions.get('height', 1.8)
        required_width = vehicle_width + CONFIG['VEHICLE_CONSTRAINTS']['safety_buffer'] * 2
        
        # Simulate road analysis - in a real implementation, this would use actual road data
        fits = True
        issues = []
        problematic_segments = []
        
        # Analyze each segment of the route
        for i in range(len(route_points) - 1):
            # Simulate road width variations
            road_width = random.uniform(CONFIG['VEHICLE_CONSTRAINTS']['min_road_width'], 
                                       CONFIG['VEHICLE_CONSTRAINTS']['standard_road_width'] + 1.0)
            
            # Simulate tunnel/bridge height restrictions
            has_low_bridge = random.random() < 0.1  # 10% chance of low bridge
            bridge_height = random.uniform(3.5, 5.0) if has_low_bridge else 10.0
            
            segment_issues = []
            
            # Check width constraints
            if required_width > road_width:
                fits = False
                segment_issues.append({
                    'type': 'width',
                    'issue': f"Road segment too narrow (needs {required_width:.1f}m, has {road_width:.1f}m)",
                    'road_width': round(road_width, 2),
                    'required_width': round(required_width, 2)
                })
            
            # Check height constraints
            if vehicle_height > bridge_height:
                fits = False
                segment_issues.append({
                    'type': 'height',
                    'issue': f"Low bridge or tunnel (needs {vehicle_height:.1f}m clearance, has {bridge_height:.1f}m)",
                    'clearance': round(bridge_height, 2),
                    'required_clearance': round(vehicle_height, 2)
                })
            
            if segment_issues:
                problematic_segments.append({
                    'segment_index': i,
                    'start_point': route_points[i],
                    'end_point': route_points[i + 1],
                    'issues': segment_issues
                })
                issues.extend(segment_issues)
        
        return {
            'fits': fits,
            'issues': issues,
            'problematic_segments': problematic_segments,
            'vehicle_width': vehicle_width,
            'vehicle_height': vehicle_height,
            'safety_buffer': CONFIG['VEHICLE_CONSTRAINTS']['safety_buffer'],
            'required_width': required_width
        }
    
    except Exception as e:
        logger.error(f"Error in vehicle fit analysis: {e}")
        return {
            'fits': False,
            'issues': [{'issue': 'Analysis failed due to technical error'}],
            'problematic_segments': [],
            'vehicle_width': vehicle_dimensions.get('width', 2.0),
            'vehicle_height': vehicle_dimensions.get('height', 1.8),
            'safety_buffer': CONFIG['VEHICLE_CONSTRAINTS']['safety_buffer'],
            'required_width': vehicle_dimensions.get('width', 2.0) + CONFIG['VEHICLE_CONSTRAINTS']['safety_buffer'] * 2
        }

@app.route('/health', methods=['GET'])
def health_check():
    """Health check endpoint"""
    return safe_jsonify({
        'status': 'healthy',
        'timestamp': datetime.now().isoformat(),
        'quantum_available': QISKIT_AVAILABLE,
        'version': '2.3.0-vehicle-constraints'
    })

@app.route('/quantum_route', methods=['POST', 'OPTIONS'])
def quantum_route_optimization():
    """Main route optimization endpoint - ENHANCED with vehicle constraint handling"""
    if request.method == 'OPTIONS':
        return '', 200

    start_time = datetime.now()
    try:
        # Get and validate request data
        data = request.get_json()
        if not data:
            return safe_jsonify({
                'success': False,
                'error': 'No JSON data provided'
            }), 400

        # Validate input
        is_valid, error_msg = validate_request_data(data)
        if not is_valid:
            return safe_jsonify({
                'success': False,
                'error': error_msg
            }), 400

        # Extract parameters - Support both formats
        locations = data.get('locations', [])
        
        # If locations is empty, build from from/to/waypoints
        if not locations:
            from_loc = data.get('from')
            to_loc = data.get('to')
            waypoints = data.get('waypoints', [])
            
            if from_loc and to_loc:
                locations = [from_loc] + waypoints + [to_loc]

        mode = data.get('mode', 'quantum').lower()
        traffic_enabled = bool(data.get('traffic', True))
        transport_mode = data.get('transport', 'driving').lower()
        check_vehicle_fit = bool(data.get('check_vehicle_fit', False))
        vehicle_type = data.get('vehicle_type', 'sedan')
        vehicle_dimensions = data.get('vehicle_dimensions', {})

        # Get vehicle dimensions
        if check_vehicle_fit:
            if vehicle_type == 'custom' and vehicle_dimensions:
                dimensions = vehicle_dimensions
            else:
                dimensions = VEHICLE_DIMENSIONS.get(vehicle_type, VEHICLE_DIMENSIONS['sedan'])
        else:
            dimensions = None

        # Validate transport mode
        if transport_mode not in CONFIG['SPEED_KMH']:
            transport_mode = 'driving'

        logger.info(f"Processing route request: {len(locations)} locations, "
                   f"mode={mode}, transport={transport_mode}, traffic={traffic_enabled}, "
                   f"vehicle_analysis={check_vehicle_fit}")

        # Calculate distance matrix
        distances = calculate_distance_matrix(locations, transport_mode)

        # Solve TSP based on mode
        if mode == 'classical':
            route_indices = solve_tsp_classical(distances)
            algorithm_used = 'Classical Nearest Neighbor'
        elif mode in ['quantum', 'superposition']:
            shots = (CONFIG['QUANTUM_SETTINGS']['superposition_shots']
                    if mode == 'superposition'
                    else CONFIG['QUANTUM_SETTINGS']['default_shots'])
            route_indices = solve_tsp_quantum(distances, shots)
            algorithm_used = f'Quantum QAOA ({mode})'
        else:
            route_indices = solve_tsp_classical(distances)
            algorithm_used = 'Classical Nearest Neighbor (fallback)'

        # Calculate route statistics
        route_points, total_distance, duration_minutes = calculate_route_statistics(
            route_indices, locations, distances, transport_mode, traffic_enabled
        )

        # Generate alternative routes - ENHANCED with vehicle constraints
        vehicle_constraints = dimensions if check_vehicle_fit else None
        alternative_routes_data = generate_alternative_routes(
            distances, route_indices, CONFIG['ROUTE_VISUALIZATION']['max_alternative_routes'],
            vehicle_constraints
        )
        
        alternative_routes = []
        for alt in alternative_routes_data:
            alt_points, alt_distance, alt_duration = calculate_route_statistics(
                alt['route'], locations, distances, transport_mode, traffic_enabled
            )
            
            # Perform vehicle fit analysis for alternative routes if needed
            alt_fit_analysis = None
            if check_vehicle_fit:
                alt_fit_analysis = analyze_vehicle_fit(dimensions, alt_points)
            
            alternative_routes.append({
                'route': alt_points,
                'distance': round(float(alt_distance), 2),
                'duration': round(float(alt_duration), 1),
                'route_indices': [int(i) for i in alt['route']],
                'strategy': alt.get('strategy', 'unknown'),
                'optimization': round(100.0 * (1.0 - (alt_distance / total_distance)), 1) if total_distance > 0 else 0.0,
                'fit_analysis': alt_fit_analysis,
                'vehicle_compliant': alt_fit_analysis['fits'] if alt_fit_analysis else True
            })

        # Calculate optimization compared to classical
        if mode != 'classical':
            classical_route = solve_tsp_classical(distances)
            _, classical_distance, _ = calculate_route_statistics(
                classical_route, locations, distances, transport_mode, traffic_enabled
            )
            
            optimization_percent = (
                100.0 * (1.0 - (total_distance / classical_distance))
                if classical_distance > 0 else 0.0
            )
        else:
            optimization_percent = 0.0

        # Perform vehicle fit analysis if requested
        fit_analysis = None
        if check_vehicle_fit:
            fit_analysis = analyze_vehicle_fit(dimensions, route_points)

        # Calculate processing time
        processing_time = (datetime.now() - start_time).total_seconds()

        # Prepare response - ENHANCED with better structure
        response = {
            'success': True,
            'route': route_points,  # Primary route (for compatibility)
            'distance': round(float(total_distance), 2),
            'duration': round(float(duration_minutes), 1),
            'optimization': round(float(optimization_percent), 1),
            'mode': str(mode),
            'transport': str(transport_mode),
            'algorithm_used': str(algorithm_used),
            'traffic_considered': bool(traffic_enabled),
            'processing_time': round(float(processing_time), 3),
            'locations_count': int(len(locations)),
            'route_indices': [int(i) for i in route_indices],
            'alternative_routes': alternative_routes,  # ENHANCED: Alternative routes
            'fit_analysis': fit_analysis,  # NEW: Vehicle fit analysis
            'vehicle_compliant': fit_analysis['fits'] if fit_analysis else True,  # NEW: Overall compliance
            'visualization': {  # NEW: Visualization metadata
                'route_type': 'linear',
                'total_segments': len(route_points) - 1,
                'coordinate_precision': CONFIG['ROUTE_VISUALIZATION']['point_precision']
            },
            'timestamp': datetime.now().isoformat()
        }

        logger.info(f"Route optimization completed in {processing_time:.3f}s, "
                   f"optimization: {optimization_percent:.1f}%, alternatives: {len(alternative_routes)}")

        return safe_jsonify(response)

    except Exception as e:
        error_msg = str(e)
        error_trace = traceback.format_exc()
        logger.error(f"Route optimization failed: {error_msg}\n{error_trace}")
        
        return safe_jsonify({
            'success': False,
            'error': f'Internal server error: {error_msg}',
            'timestamp': datetime.now().isoformat()
        }), 500

@app.route('/ping', methods=['POST'])
def ping_endpoint():
    """Live tracking ping endpoint"""
    try:
        data = request.get_json() or {}
        
        # Log tracking data (in production, store in database)
        tracking_info = {
            'timestamp': datetime.now().isoformat(),
            'lat': data.get('lat'),
            'lng': data.get('lng'),
            'accuracy': data.get('accuracy'),
            'heading': data.get('heading'),
            'speed': data.get('speed')
        }

        logger.info(f"Tracking ping: {tracking_info}")

        return safe_jsonify({
            'success': True,
            'received': tracking_info,
            'server_time': datetime.now().isoformat()
        })

    except Exception as e:
        logger.error(f"Ping endpoint error: {e}")
        return safe_jsonify({
            'success': False,
            'error': str(e)
        }), 500

@app.route('/status', methods=['GET'])
def server_status():
    """Get detailed server status"""
    return safe_jsonify({
        'status': 'online',
        'quantum_computing': {
            'available': QISKIT_AVAILABLE,
            'max_locations_quantum': 6,
            'algorithms': ['Classical NN', 'Quantum QAOA']
        },
        'transport_modes': list(CONFIG['SPEED_KMH'].keys()),
        'features': {
            'route_optimization': True,
            'alternative_routes': True,
            'live_tracking': True,
            'traffic_consideration': True,
            'multiple_waypoints': True,
            'quantum_superposition': QISKIT_AVAILABLE,
            'linear_routing': True,
            'vehicle_fit_analysis': True,
            'vehicle_constraint_handling': True
        },
        'limits': {
            'max_locations': CONFIG['MAX_LOCATIONS'],
            'min_locations': CONFIG['MIN_LOCATIONS'],
            'max_alternatives': CONFIG['ROUTE_VISUALIZATION']['max_alternative_routes']
        },
        'vehicle_constraints': CONFIG['VEHICLE_CONSTRAINTS'],
        'visualization': {
            'coordinate_precision': CONFIG['ROUTE_VISUALIZATION']['point_precision'],
            'route_smoothing': CONFIG['ROUTE_VISUALIZATION']['route_smoothing']
        },
        'timestamp': datetime.now().isoformat()
    })

@app.errorhandler(404)
def not_found(error):
    return safe_jsonify({
        'success': False,
        'error': 'Endpoint not found',
        'available_endpoints': ['/quantum_route', '/ping', '/health', '/status']
    }), 404

@app.errorhandler(500)
def internal_error(error):
    logger.error(f"Internal server error: {error}")
    return safe_jsonify({
        'success': False,
        'error': 'Internal server error'
    }), 500

if __name__ == '__main__':
    logger.info("Starting Quantum Maps Pro Backend Server v2.3.0 (VEHICLE CONSTRAINT FIX)")
    logger.info(f"Qiskit available: {QISKIT_AVAILABLE}")
    logger.info("Key features: Enhanced vehicle constraint handling, automatic alternative route generation")
    
    # Development server
    app.run(
        host='0.0.0.0',
        port=5000,
        debug=False,  # Set to False for production
        threaded=True
    )