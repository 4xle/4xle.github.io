"""A small, offline re-implementation of a monthly disturbance-composite ETL.

Many satellite passes over a grid cell go in; one categorical status map per
cell per month comes out, plus a forest-only twin. Everything here runs on
synthetic numpy arrays: no network, no GDAL, no cloud.
"""

NODATA = 255
