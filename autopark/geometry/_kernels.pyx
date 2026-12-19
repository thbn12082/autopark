# cython: language_level=3
"""Kiểm vùng thân xe quét qua. Giữ thứ tự tia để trả đúng điểm chặn đầu tiên."""
from libc.math cimport sin, cos, fabs, isfinite
from libcpp.vector cimport vector
from libcpp.map cimport map as cppmap
from libcpp.utility cimport pair
from libc.math cimport floor
from cython.operator cimport dereference as deref
cimport cython


cdef struct Frame:
    double x, y, c, s


@cython.boundscheck(False)
@cython.wraparound(False)
def hit(const double[::1] xs, const double[::1] ys, int direction, double horizon,
        tuple kappas, double left, double right, double half, int n):
    cdef vector[Frame] frames
    cdef Frame f
    cdef double k, dist, angle, dx, dy, lx
    cdef Py_ssize_t i, j, count = xs.shape[0]
    if count != ys.shape[0] or n <= 0 or n > 100000 or not isfinite(horizon):
        raise ValueError("Sai kích thước dải kiểm thân xe")
    if count == 0:
        return -1
    for k in kappas:
        for j in range(n+1):
            dist = direction*horizon*j/n
            if fabs(k) < 1e-9:
                f.x, f.y, f.c, f.s = dist, 0., 1., 0.
            else:
                angle = dist*k
                f.c, f.s = cos(angle), sin(angle)
                f.x, f.y = f.s/k, (1.-f.c)/k
            frames.push_back(f)
    cdef Py_ssize_t total = frames.size()
    with nogil:
        for i in range(count):
            for j in range(total):
                f = frames[j]
                dx, dy = xs[i]-f.x, ys[i]-f.y
                lx = f.c*dx + f.s*dy
                if left <= lx <= right and fabs(-f.s*dx + f.c*dy) <= half:
                    break
            else:
                continue
            break
        else:
            i = -1
    return i


cdef struct Box:
    double x, y, ux, uy, vx, vy, hx, hy, rr


cdef struct Cells:
    int left, right, low, high


ctypedef pair[int, int] Cell
ctypedef vector[Py_ssize_t] Indices
ctypedef cppmap[Cell, Indices] Grid


cdef inline bint _cover(double x, double y, double ex, double ey, double size, Cells* cells) noexcept:
    # Ngoài miền tính chỉ số an toàn, kiểm trực tiếp mọi vật. Trong
    # miền này 1 nm lớn hơn hai lần độ phân giải số thực của tọa độ.
    if not (fabs(x)<=1e6 and fabs(y)<=1e6 and 0.<=ex<=1e6 and 0.<=ey<=1e6
            and size>=.1 and isfinite(size)):
        return False
    cells.left = <int>floor((x-ex-1e-9)/size)
    cells.right = <int>floor((x+ex+1e-9)/size)
    cells.low = <int>floor((y-ey-1e-9)/size)
    cells.high = <int>floor((y+ey+1e-9)/size)
    return (<long long>(cells.right-cells.left+1))*(cells.high-cells.low+1) <= 64


cdef inline bint _overlap(const Box& o, double x, double y, double c, double s,
                          double hl, double hw) noexcept:
    cdef double dx=o.x-x, dy=o.y-y, a, b
    if dx*dx + dy*dy > o.rr:
        return False
    # Bốn trục tách của hai hình chữ nhật. Tiếp xúc vẫn tính là vướng.
    a = fabs(c*o.ux+s*o.uy)
    b = fabs(c*o.vx+s*o.vy)
    return (fabs(dx*c+dy*s) <= hl+o.hx*a+o.hy*b
            and fabs(-dx*s+dy*c) <= hw+o.hx*b+o.hy*a
            and fabs(dx*o.ux+dy*o.uy) <= o.hx+hl*a+hw*b
            and fabs(dx*o.vx+dy*o.vy) <= o.hy+hl*b+hw*a)


@cython.final
cdef class BoxIndex:
    """Lưới vật cản chỉ đọc. Truy vấn không cấp phát tập hay sắp xếp chỉ số."""

    cdef Grid grid
    cdef Indices large
    cdef vector[Box] boxes
    cdef double hl, hw, offset, size, xmin, xmax, ymin, ymax

    def __cinit__(self, tuple obstacles, double hl, double hw, double offset,
                  double size, bounds, check):
        cdef Py_ssize_t n=len(obstacles), i
        cdef int ix, iy
        cdef double ex, ey
        cdef Cells cells
        cdef Box box
        self.hl, self.hw, self.offset, self.size = hl, hw, offset, size
        self.xmin, self.ymin = bounds.xmin, bounds.ymin
        self.xmax, self.ymax = bounds.xmax, bounds.ymax
        self.boxes.reserve(n)
        for i in range(n):
            if i%64 == 0:
                check()
            (box.x,box.y,box.ux,box.uy,box.vx,box.vy,box.hx,box.hy,box.rr) = obstacles[i]
            self.boxes.push_back(box)
            if n < 32:
                continue
            ex = fabs(box.ux)*box.hx + fabs(box.vx)*box.hy
            ey = fabs(box.uy)*box.hx + fabs(box.vy)*box.hy
            if not _cover(box.x, box.y, ex, ey, size, &cells):
                self.large.push_back(i)
                continue
            for ix in range(cells.left,cells.right+1):
                for iy in range(cells.low,cells.high+1):
                    self.grid[Cell(ix,iy)].push_back(i)

    def __deepcopy__(self, memo):
        return self

    def pose_ok(self, double x, double y, double yaw):
        cdef double c, s, ex, ey
        cdef int ix, iy
        cdef size_t i
        cdef Cells cells
        cdef Grid.iterator found
        cdef const Indices* ids
        if not (isfinite(x) and isfinite(y) and isfinite(yaw)):
            return False
        c, s = cos(yaw), sin(yaw)
        x += c*self.offset
        y += s*self.offset
        ex = self.hl*fabs(c) + self.hw*fabs(s)
        ey = self.hl*fabs(s) + self.hw*fabs(c)
        if x-ex < self.xmin or x+ex > self.xmax or y-ey < self.ymin or y+ey > self.ymax:
            return False
        if self.boxes.size() < 32 or not _cover(x,y,ex,ey,self.size,&cells):
            for i in range(self.boxes.size()):
                if _overlap(self.boxes[i],x,y,c,s,self.hl,self.hw):
                    return False
            return True
        for i in range(self.large.size()):
            if _overlap(self.boxes[self.large[i]],x,y,c,s,self.hl,self.hw):
                return False
        for ix in range(cells.left,cells.right+1):
            for iy in range(cells.low,cells.high+1):
                found = self.grid.find(Cell(ix,iy))
                if found == self.grid.end():
                    continue
                ids = &deref(found).second
                for i in range(ids[0].size()):
                    if _overlap(self.boxes[ids[0][i]],x,y,c,s,self.hl,self.hw):
                        return False
        return True
