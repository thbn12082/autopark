# cython: language_level=3
"""Vòng trong dựng lưới tia và tuyến tính hóa C1. Đầu vào đã đổi sang mét."""
from libc.math cimport floor, fmin, fmax, fabs, isfinite, sqrt
from libc.stdint cimport int64_t
cimport cython
import numpy as np


@cython.boundscheck(False)
@cython.wraparound(False)
@cython.cdivision(True)
def refine_samples(const double[:, ::1] field not None, const double[:, :] points not None,
                   double c, double s, double tx, double ty, double x0, double y0,
                   double res, double outside, double trunc, double sigma):
    """Gộp xoay điểm, tra lưới và tính phần dư của một bước tinh chỉnh C1."""
    cdef Py_ssize_t i, col, row, n=points.shape[0], h=field.shape[0], w=field.shape[1]
    if (points.shape[1] != 2 or h < 2 or w < 2 or not (res > 0. and sigma > 0.)):
        raise ValueError("Sai lưới hoặc tỷ lệ khi tinh chỉnh C1")
    data = np.empty((4, n), dtype=np.float64)
    mask = np.empty(n, dtype=np.uint8)
    cdef double[:,::1] v=data
    cdef unsigned char[::1] inside=mask
    cdef double x,y,u,t,p,q,a,b,e,f,d,r
    with nogil:
        for i in range(n):
            x, y = points[i,0], points[i,1]
            u = (c*x - s*y + tx - x0)/res - .5
            t = (s*x + c*y + ty - y0)/res - .5
            if 0. <= u < w-1 and 0. <= t < h-1:
                col, row = <Py_ssize_t>u, <Py_ssize_t>t
                p, q = u-col, t-row
                a,b = field[row,col], field[row,col+1]
                e,f = field[row+1,col], field[row+1,col+1]
                d = (1.-q)*((1.-p)*a+p*b) + q*((1.-p)*e+p*f)
                v[1,i] = ((1.-q)*(b-a)+q*(f-e))/res
                v[2,i] = ((1.-p)*(e-a)+p*(f-b))/res
                inside[i] = 1
            else:
                d = outside
                v[1,i] = v[2,i] = 0.
                inside[i] = 0
            v[0,i] = d
            r = (trunc if d > trunc else d)/sigma
            v[3,i] = r*r
    # Giữ đúng phép cộng và thứ tự làm tròn của nhánh NumPy.
    return float(np.log1p(data[3]).sum()), (data[0],data[1],data[2],mask.view(np.bool_))


@cython.boundscheck(False)
@cython.wraparound(False)
def trace(int[:, ::1] passes, int[:, ::1] crossings,
          const int64_t[::1] counts, const double[::1] cs, const double[::1] sn,
          double px, double py, double x0, double y0, double res):
    """Giữ phép lấy mẫu nửa ô và quy tắc không suy ô trống chỉ từ một đỉnh."""
    cdef Py_ssize_t n=counts.shape[0], rows=passes.shape[0], cols=passes.shape[1]
    cdef Py_ssize_t i, k, r, c, ra=0, ca=0
    cdef double dr, dc, d, step=res/2, tx, ty
    cdef bint prev, cross=crossings is not None
    if n != cs.shape[0] or n != sn.shape[0] or not isfinite(res) or res <= 0:
        raise ValueError("Sai kích thước chùm tia C1")
    if cross and (crossings.shape[0] != rows or crossings.shape[1] != cols):
        raise ValueError("Sai kích thước lưới giao cắt")
    with nogil:
        for i in range(n):
            prev = False
            for k in range(counts[i]):
                d = k*step
                dr = floor((py + d*sn[i] - y0)/res)
                dc = floor((px + d*cs[i] - x0)/res)
                if not (0 <= dr < rows and 0 <= dc < cols):
                    prev = False
                    continue
                r, c = <Py_ssize_t>dr, <Py_ssize_t>dc
                if not prev or r != ra or c != ca:
                    passes[r,c] += 1
                if cross and prev and r != ra and c != ca and cs[i] != 0 and sn[i] != 0:
                    tx = (x0 + max(ca,c)*res - px)/cs[i]
                    ty = (y0 + max(ra,r)*res - py)/sn[i]
                    if fmin(fmax(tx,ty),d) - fmax(fmin(tx,ty),(k-1)*step) > 1e-6:
                        if tx < ty:
                            crossings[ra,c] += 1
                        else:
                            crossings[r,ca] += 1
                ra, ca, prev = r, c, True


@cython.boundscheck(False)
@cython.wraparound(False)
def jacobian(const double[:] px, const double[:] py, const double[:] d, const double[:] gx,
             const double[:] gy, double c, double s, double trunc, double sigma):
    """Tính đạo hàm và trọng số Cauchy chung cho bản đồ cố định và hai vòng liên tiếp."""
    cdef Py_ssize_t i, j=0, n=d.shape[0]
    cdef double q
    if n != px.shape[0] or n != py.shape[0] or n != gx.shape[0] or n != gy.shape[0] or sigma <= 0:
        raise ValueError("Thiếu điểm hoặc sai độ lệch chuẩn C1")
    jac = np.empty((n,3))
    r = np.empty(n)
    w = np.empty(n)
    cdef double[:,::1] jj=jac
    cdef double[::1] rr=r, ww=w
    with nogil:
        for i in range(n):
            if d[i] < trunc:
                rr[j] = d[i]
                q = d[i]/sigma
                ww[j] = 1./(1.+q*q)
                jj[j,0],jj[j,1] = gx[i],gy[i]
                jj[j,2] = gx[i]*(-s*px[i]-c*py[i])+gy[i]*(c*px[i]-s*py[i])
                j += 1
    return jac[:j], r[:j], w[:j]


cdef inline double _wall_product(double a, double b) noexcept nogil:
    # Làm tròn từng tích như NumPy, tránh FMA đổi kết quả sát ngưỡng trên ARM.
    cdef volatile double p = a * b
    return p


cdef void _check_wall_grid(const double[:, ::1] field, const unsigned char[:, ::1] occ,
                           double res) except *:
    if (field.shape[0] < 2 or field.shape[1] < 2 or not isfinite(res) or res <= 0
            or field.shape[0] != occ.shape[0] or field.shape[1] != occ.shape[1]):
        raise ValueError("Lưới khoảng cách và mặt nạ vật cản không hợp lệ")


@cython.boundscheck(False)
@cython.wraparound(False)
@cython.cdivision(True)
cdef inline double _wall_distance(const double[:, ::1] field, const unsigned char[:, ::1] occ,
                                  double x0, double y0, double res, double outside,
                                  double x, double y) noexcept nogil:
    cdef double u = (x - x0) / res - 0.5
    cdef double v = (y - y0) / res - 0.5
    cdef double col = floor(u), row = floor(v)
    cdef double fu, fv, top, bottom, d, gap
    cdef Py_ssize_t r, c
    # Kiểm biên trước khi ép kiểu và đọc bốn tâm ô.
    if not (0 <= col < field.shape[1] - 1 and 0 <= row < field.shape[0] - 1):
        return outside
    r, c = <Py_ssize_t>row, <Py_ssize_t>col
    fu, fv = u - col, v - row
    top = _wall_product(1 - fu, field[r, c]) + _wall_product(fu, field[r, c + 1])
    bottom = _wall_product(1 - fu, field[r + 1, c]) + _wall_product(fu, field[r + 1, c + 1])
    d = _wall_product(1 - fv, top) + _wall_product(fv, bottom)
    if occ[r, c] and occ[r + 1, c + 1]:
        gap = fabs(fu - fv) * res / sqrt(2.0)
        if gap < d:
            d = gap
    if occ[r, c + 1] and occ[r + 1, c]:
        gap = fabs(fu + fv - 1) * res / sqrt(2.0)
        if gap < d:
            d = gap
    return d


@cython.boundscheck(False)
@cython.wraparound(False)
def core_distance(const double[:, ::1] field not None, const unsigned char[:, ::1] occ not None,
                  double x0, double y0, double res, double outside,
                  const double[:] x not None, const double[:] y not None):
    """Mượn lưới chỉ đọc, trả mảng khoảng cách mới theo mét, không I/O."""
    cdef Py_ssize_t i, n = x.shape[0]
    _check_wall_grid(field, occ, res)
    if n != y.shape[0]:
        raise ValueError("Hai mảng tọa độ phải cùng chiều dài")
    result = np.empty(n, np.float64)
    cdef double[::1] out = result
    with nogil:
        for i in range(n):
            out[i] = _wall_distance(field, occ, x0, y0, res, outside, x[i], y[i])
    return result


@cython.boundscheck(False)
@cython.wraparound(False)
def through_walls(const double[:, ::1] field not None, const unsigned char[:, ::1] occ not None,
                  double x0, double y0, double res, double outside,
                  const int64_t[::1] counts not None, const double[::1] cs not None,
                  const double[::1] sn not None, double px, double py, double min_range):
    """Nhận số mẫu và hướng từng tia, trả mặt nạ mới, không sửa bản đồ hoặc thực hiện I/O."""
    cdef Py_ssize_t i, n = counts.shape[0]
    cdef int64_t k
    cdef double step = res / 4.0
    cdef double dist, x, y
    _check_wall_grid(field, occ, res)
    if n != cs.shape[0] or n != sn.shape[0]:
        raise ValueError("Sai kích thước chùm tia kiểm xuyên tường")
    result = np.zeros(n, np.bool_)
    cdef unsigned char[::1] out = result.view(np.uint8)
    with nogil:
        for i in range(n):
            if counts[i] < 0:
                raise ValueError("Số mẫu trên tia không được âm")
            for k in range(counts[i]):
                dist = min_range + _wall_product(k, step)
                x = px + _wall_product(dist, cs[i])
                y = py + _wall_product(dist, sn[i])
                if _wall_distance(field, occ, x0, y0, res, outside, x, y) < 0.25 * res:
                    out[i] = 1
                    break
    return result
