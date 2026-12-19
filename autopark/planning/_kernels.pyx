# cython: language_level=3
"""Trường chi phí 8 hướng cho Hybrid A*. Gọi lại chốt hủy ở từng nút."""
from libc.math cimport sqrt, INFINITY
from libcpp.queue cimport priority_queue
from libcpp.utility cimport pair
from libcpp.vector cimport vector
cimport cython


@cython.boundscheck(False)
@cython.wraparound(False)
def distances(const unsigned char[::1] blocked, Py_ssize_t ny, double res,
              Py_ssize_t gi, Py_ssize_t gj, check):
    cdef Py_ssize_t n=blocked.shape[0], nx, i, j, idx, a, b, q
    if ny <= 0 or n % ny or not (0 <= gi < n//ny and 0 <= gj < ny) or res <= 0:
        raise ValueError("Đích nằm ngoài lưới Hybrid A*")
    nx = n//ny
    cdef vector[double] dist = vector[double](n, INFINITY)
    cdef priority_queue[pair[double, Py_ssize_t]] todo
    cdef double d, step, nd, diag = res*sqrt(2.)
    idx = gi*ny+gj
    dist[idx] = 0.
    # Hàng đợi cực đại dùng cả khoảng cách và chỉ số âm để giữ thứ tự hòa.
    todo.push(pair[double, Py_ssize_t](0., -idx))
    while not todo.empty():
        check()
        d, idx = -todo.top().first, -todo.top().second
        todo.pop()
        if d > dist[idx]:
            continue
        i, j = idx//ny, idx%ny
        for a in range(i-1, i+2):
            if a < 0 or a >= nx:
                continue
            for b in range(j-1, j+2):
                if b < 0 or b >= ny or (a == i and b == j):
                    continue
                q = a*ny+b
                step = diag if a != i and b != j else res
                nd = d + (4.*step if blocked[q] else step)
                if nd < dist[q]:
                    dist[q] = nd
                    todo.push(pair[double, Py_ssize_t](-nd, -q))
    check()
    return tuple(<list>dist)
