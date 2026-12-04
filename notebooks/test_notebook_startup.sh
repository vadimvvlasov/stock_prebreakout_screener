#!/bin/bash
# Test that each notebook can start in marimo edit mode

NOTEBOOKS=(
    "01_data_quality_explorer.py"
    "02_swing_points_demo.py"
    "03_resistance_clustering.py"
    "04_base_detection.py"
    "05_prior_impulse_analysis.py"
    "06_rs_line_analysis.py"
    "07_full_screener_demo.py"
    "08_multi_stock_comparison.py"
)

echo "=============================================================="
echo "NOTEBOOK STARTUP TEST"
echo "=============================================================="
echo

PASSED=0
FAILED=0

for NOTEBOOK in "${NOTEBOOKS[@]}"; do
    echo "Testing: $NOTEBOOK"
    echo "--------------------------------------------------------------"
    
    # Start marimo in background
    timeout 15 uv run marimo edit "notebooks/$NOTEBOOK" > /tmp/marimo_test.log 2>&1 &
    PID=$!
    
    # Wait for server to start (check for URL in output)
    sleep 8
    
    # Check if process is still running and URL appeared in log
    if ps -p $PID > /dev/null 2>&1; then
        if grep -q "URL: http://localhost" /tmp/marimo_test.log; then
            echo "  ✓ PASS: Notebook opened successfully"
            ((PASSED++))
        else
            echo "  ✗ FAIL: Server started but no URL found"
            ((FAILED++))
        fi
        # Kill the process
        kill $PID 2>/dev/null
        wait $PID 2>/dev/null
    else
        echo "  ✗ FAIL: Process terminated unexpectedly"
        cat /tmp/marimo_test.log
        ((FAILED++))
    fi
    
    echo
    sleep 2
done

echo "=============================================================="
echo "SUMMARY"
echo "=============================================================="
echo "Passed: $PASSED"
echo "Failed: $FAILED"
echo "Total:  $((PASSED + FAILED))"

if [ $FAILED -gt 0 ]; then
    exit 1
fi
