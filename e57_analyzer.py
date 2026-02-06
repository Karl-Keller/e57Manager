#!/usr/bin/env python3
"""
E57 File Type Analyzer
Determines whether an E57 file is structured, unified, or unstructured.

Usage:
    python e57_analyzer.py <path_to_e57_file>
    
Requirements:
    pip install pye57

Author: Karl / KCI Technologies
"""

import sys
import json
from pathlib import Path
from dataclasses import dataclass, field, asdict
from typing import Optional

try:
    import pye57
except ImportError:
    print("Error: pye57 library required. Install with: pip install pye57")
    sys.exit(1)


@dataclass
class ScanInfo:
    """Information about a single scan/Data3D element."""
    index: int
    guid: Optional[str] = None
    name: Optional[str] = None
    point_count: int = 0
    has_row_index: bool = False
    has_column_index: bool = False
    has_spherical: bool = False
    has_cartesian: bool = False
    has_intensity: bool = False
    has_color: bool = False
    has_images: bool = False
    row_bounds: Optional[tuple] = None
    column_bounds: Optional[tuple] = None


@dataclass
class E57Analysis:
    """Complete analysis of an E57 file."""
    filepath: str
    file_size_mb: float
    scan_count: int
    total_points: int
    is_structured: bool
    is_unified: bool
    classification: str  # "structured", "unified", or "unstructured"
    confidence: str  # "high", "medium", "low"
    reasons: list = field(default_factory=list)
    scans: list = field(default_factory=list)
    coordinate_system: str = "unknown"
    has_images: bool = False
    has_transforms: bool = False


def analyze_e57(filepath: str) -> E57Analysis:
    """
    Analyze an E57 file to determine its structure type.
    
    Args:
        filepath: Path to the E57 file
        
    Returns:
        E57Analysis object with complete analysis
    """
    path = Path(filepath)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {filepath}")
    
    file_size_mb = path.stat().st_size / (1024 * 1024)
    
    # Open the E57 file
    try:
        e57 = pye57.E57(str(path))
    except pye57.libe57.E57Exception as e:
        error_msg = str(e)
        if "ErrorBadFileLength" in error_msg:
            raise ValueError(
                f"E57 file is truncated or corrupted. "
                f"Header expects a larger file than exists on disk. "
                f"Re-export from source software. Original error: {e}"
            )
        elif "ErrorBadCRC" in error_msg:
            raise ValueError(
                f"E57 file has CRC checksum errors (data corruption). "
                f"Re-export or re-download the file. Original error: {e}"
            )
        else:
            raise
    
    scan_count = e57.scan_count
    scans = []
    total_points = 0
    
    # Indicators for classification
    has_row_column_indices = False
    has_multiple_scans = scan_count > 1
    all_scans_have_structure = True
    has_spherical_coords = False
    has_images_global = False
    has_transforms = False
    
    # Analyze each scan
    for i in range(scan_count):
        header = e57.get_header(i)
        
        scan_info = ScanInfo(index=i)
        scan_info.point_count = header.point_count
        total_points += header.point_count
        
        # Check for GUID and name (use try/except as pye57 throws on missing)
        try:
            scan_info.guid = header.guid
        except Exception:
            pass
        try:
            scan_info.name = header.name
        except Exception:
            pass
            
        # Check available point fields
        point_fields = header.point_fields
        
        # Row/column indices indicate structured data
        scan_info.has_row_index = 'rowIndex' in point_fields
        scan_info.has_column_index = 'columnIndex' in point_fields
        
        if scan_info.has_row_index or scan_info.has_column_index:
            has_row_column_indices = True
        else:
            all_scans_have_structure = False
            
        # Check coordinate types
        scan_info.has_cartesian = all(f in point_fields for f in ['cartesianX', 'cartesianY', 'cartesianZ'])
        scan_info.has_spherical = all(f in point_fields for f in ['sphericalRange', 'sphericalAzimuth', 'sphericalElevation'])
        
        if scan_info.has_spherical:
            has_spherical_coords = True
            
        # Check for intensity and color
        scan_info.has_intensity = 'intensity' in point_fields
        scan_info.has_color = all(f in point_fields for f in ['colorRed', 'colorGreen', 'colorBlue'])
        
        # Check for index bounds (strong indicator of structure)
        # pye57 throws exceptions on missing elements, so use try/except
        try:
            scan_info.row_bounds = (header.rowMinimum, header.rowMaximum)
        except Exception:
            pass
        try:
            scan_info.column_bounds = (header.columnMinimum, header.columnMaximum)
        except Exception:
            pass
            
        # Check for transformation (indicates registration was done)
        try:
            rot = header.rotation
            has_transforms = True
        except Exception:
            pass
        try:
            trans = header.translation
            has_transforms = True
        except Exception:
            pass
            
        scans.append(scan_info)
    
    # Check for images
    try:
        has_images_global = e57.image_count > 0
    except Exception:
        pass
    
    # Classification logic
    reasons = []
    
    # Determine coordinate system
    if has_spherical_coords:
        coord_system = "spherical"
    elif all(s.has_cartesian for s in scans):
        coord_system = "cartesian"
    else:
        coord_system = "mixed"
    
    # Classification decision tree
    is_structured = False
    is_unified = False
    confidence = "high"
    
    if scan_count == 1 and not has_row_column_indices:
        # Single scan without grid indices = unified or unstructured
        is_unified = True
        classification = "unified"
        reasons.append(f"Single scan with {total_points:,} points, no grid indices")
        
        if not has_transforms:
            reasons.append("No registration transforms present")
        
        # Could be unstructured if from SLAM/mobile
        if has_spherical_coords:
            reasons.append("Spherical coordinates suggest original scanner data (possibly unstructured from source)")
            confidence = "medium"
            
    elif scan_count == 1 and has_row_column_indices:
        # Single scan WITH grid indices = structured (single station)
        is_structured = True
        classification = "structured"
        reasons.append("Single scan with row/column indices preserved")
        reasons.append(f"Grid structure maintained ({scans[0].row_bounds}, {scans[0].column_bounds})")
        
    elif scan_count > 1 and all_scans_have_structure:
        # Multiple scans all with grid indices = structured
        is_structured = True
        classification = "structured"
        reasons.append(f"{scan_count} separate scans preserved")
        reasons.append("All scans have row/column grid indices")
        if has_transforms:
            reasons.append("Registration transforms present")
        if has_images_global:
            reasons.append("Embedded images present")
            
    elif scan_count > 1 and not all_scans_have_structure:
        # Multiple scans, some without structure = partially structured
        is_structured = True  # Still counts as structured
        classification = "structured"
        structured_count = sum(1 for s in scans if s.has_row_index or s.has_column_index)
        reasons.append(f"{scan_count} scans, {structured_count} with grid indices")
        reasons.append("Partially structured - some scans may have been processed")
        confidence = "medium"
        
    else:
        # Edge cases
        classification = "unstructured"
        reasons.append("Could not determine clear structure")
        confidence = "low"
    
    # Additional context
    if has_images_global:
        reasons.append("Contains 2D imagery")
    
    e57.close()
    
    return E57Analysis(
        filepath=str(path.absolute()),
        file_size_mb=round(file_size_mb, 2),
        scan_count=scan_count,
        total_points=total_points,
        is_structured=is_structured,
        is_unified=is_unified,
        classification=classification,
        confidence=confidence,
        reasons=reasons,
        scans=[asdict(s) for s in scans],
        coordinate_system=coord_system,
        has_images=has_images_global,
        has_transforms=has_transforms
    )


def print_analysis(analysis: E57Analysis):
    """Pretty print the analysis results."""
    
    # Header
    print("\n" + "=" * 60)
    print("E57 FILE ANALYSIS")
    print("=" * 60)
    
    # File info
    print(f"\nFile: {Path(analysis.filepath).name}")
    print(f"Size: {analysis.file_size_mb:.2f} MB")
    print(f"Total Points: {analysis.total_points:,}")
    print(f"Scan Count: {analysis.scan_count}")
    
    # Classification
    print("\n" + "-" * 40)
    classification_color = {
        "structured": "\033[92m",  # Green
        "unified": "\033[93m",     # Yellow
        "unstructured": "\033[91m" # Red
    }
    reset = "\033[0m"
    
    color = classification_color.get(analysis.classification, "")
    print(f"Classification: {color}{analysis.classification.upper()}{reset}")
    print(f"Confidence: {analysis.confidence}")
    
    # Reasons
    print("\nIndicators:")
    for reason in analysis.reasons:
        print(f"  • {reason}")
    
    # Technical details
    print("\n" + "-" * 40)
    print("Technical Details:")
    print(f"  Coordinate System: {analysis.coordinate_system}")
    print(f"  Has Transforms: {analysis.has_transforms}")
    print(f"  Has Images: {analysis.has_images}")
    
    # Per-scan details
    if analysis.scan_count <= 5:  # Only show details for small number of scans
        print("\nScan Details:")
        for scan in analysis.scans:
            print(f"\n  Scan {scan['index']}:")
            print(f"    Points: {scan['point_count']:,}")
            print(f"    Row/Col Indices: {scan['has_row_index']}/{scan['has_column_index']}")
            print(f"    Cartesian: {scan['has_cartesian']}, Spherical: {scan['has_spherical']}")
            print(f"    Color: {scan['has_color']}, Intensity: {scan['has_intensity']}")
            if scan['row_bounds']:
                print(f"    Row Bounds: {scan['row_bounds']}")
            if scan['column_bounds']:
                print(f"    Column Bounds: {scan['column_bounds']}")
    else:
        print(f"\n  ({analysis.scan_count} scans - details omitted)")
    
    print("\n" + "=" * 60 + "\n")


def main():
    if len(sys.argv) < 2:
        print("Usage: python e57_analyzer.py <path_to_e57_file> [--json]")
        print("\nOptions:")
        print("  --json    Output results as JSON")
        sys.exit(1)
    
    filepath = sys.argv[1]
    output_json = "--json" in sys.argv
    
    try:
        analysis = analyze_e57(filepath)
        
        if output_json:
            # Exclude scans from JSON for brevity unless explicitly requested
            output = asdict(analysis)
            if "--full" not in sys.argv:
                output['scans'] = f"[{len(analysis.scans)} scans - use --full for details]"
            print(json.dumps(output, indent=2))
        else:
            print_analysis(analysis)
            
    except FileNotFoundError as e:
        print(f"Error: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"Error analyzing file: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
