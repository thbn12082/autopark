# cython: language_level=3
"""Hình học cung C1 và cập nhật EKF ba trạng thái, không giữ dữ liệu giữa các phiên."""
from libc.math cimport cos, sin, fabs, isfinite, sqrt
cimport cython
import numpy as np


def slope(double dt, double dx, double dy, double yaw, double turn, gyro,
          double max_rate, double tolerance):
    cdef double middle=yaw+.5*turn, angle, h, arc
    if dt <= 0:
        raise ValueError("Thời gian C1 không tăng")
    cdef double raw=(dx*cos(middle)+dy*sin(middle))/dt
    if gyro is None or raw == 0.:
        return raw
    angle=gyro
    if not isfinite(angle) or fabs(angle)>max_rate*dt or fabs(angle-turn)>tolerance:
        return raw
    h=.5*angle
    arc=(dx*cos(yaw+h)+dy*sin(yaw+h))/dt
    if 1e-9 < fabs(h) < 1.5707963267948966:
        arc *= h/sin(h)
    return arc if fabs(arc-raw) <= .025*fabs(raw) else raw


@cython.boundscheck(False)
@cython.wraparound(False)
def ekf(const double[:,::1] p, const double[:,::1] r, double dt, double dx, double dy,
        double ex, double ey, double et):
    """Giải Cholesky 3×3 rồi cập nhật Joseph. Không nghịch đảo ma trận."""
    cdef double f[3][3]
    cdef double pred[3][3]
    cdef double l[3][3]
    cdef double gain[3][3]
    cdef double rest[3][3]
    cdef double residual[3]
    cdef double s
    cdef int i,j,k,m
    if p.shape[0]!=3 or p.shape[1]!=3 or r.shape[0]!=3 or r.shape[1]!=3:
        raise ValueError("Sai kích thước hiệp phương sai")
    delta=np.empty(3)
    cov=np.empty((3,3))
    cdef double[::1] d=delta
    cdef double[:,::1] a=cov
    residual[0],residual[1],residual[2]=ex,ey,et
    for i in range(3):
        for j in range(3):
            f[i][j]=1. if i==j else 0.
    f[0][2],f[1][2]=-dy,dx
    for i in range(3):
        for j in range(3):
            s=0.
            for k in range(3):
                for m in range(3):
                    s+=f[i][k]*p[k,m]*f[j][m]
            if i==j:
                s+=((.045 if i==2 else .03)*dt)**2
            pred[i][j]=s
    for i in range(3):
        for j in range(i+1):
            s=pred[i][j]+r[i,j]
            for k in range(j):
                s-=l[i][k]*l[j][k]
            if i==j:
                if not isfinite(s) or s<=0:
                    raise ValueError("Hiệp phương sai không xác định dương")
                l[i][j]=sqrt(s)
            else:
                l[i][j]=s/l[j][j]
    for i in range(3):
        for j in range(3):
            s=pred[i][j]
            for k in range(j):
                s-=l[j][k]*gain[i][k]
            gain[i][j]=s/l[j][j]
        d[i]=0.
        for j in range(2,-1,-1):
            s=gain[i][j]
            for k in range(j+1,3):
                s-=l[k][j]*gain[i][k]
            gain[i][j]=s/l[j][j]
            rest[i][j]=(1. if i==j else 0.)-gain[i][j]
            d[i]-=rest[i][j]*residual[j]
    for i in range(3):
        for j in range(3):
            s=0.
            for k in range(3):
                for m in range(3):
                    s+=rest[i][k]*pred[k][m]*rest[j][m]+gain[i][k]*r[k,m]*gain[j][m]
            a[i,j]=s
    return delta,cov
