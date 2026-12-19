/* Hai phép tính của C1. Mọi quyết định nhận tư thế và dừng xe ở Python. */
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <stdint.h>
#include <math.h>
#include <string.h>

/* Chỉ mượn vùng nhớ liên tục, đúng kiểu, không phụ thuộc phiên bản NumPy. */
static int borrow(PyObject *obj, Py_buffer *view, const char *formats, int dim, size_t size)
{
    if (PyObject_GetBuffer(obj, view, PyBUF_C_CONTIGUOUS | PyBUF_FORMAT) < 0)
        return 0;
    if (view->ndim != dim || !view->format || strlen(view->format) != 1 ||
        !strchr(formats, view->format[0]) || view->itemsize != (Py_ssize_t)size ||
        !view->buf || (uintptr_t)view->buf % size != 0) {
        PyErr_SetString(PyExc_ValueError, "C1: mang khong dung kieu hoac kich thuoc");
        return 0;
    }
    return 1;
}

/* Tổng theo cặp với khối 128 và 8 nhánh như phép cộng float32 của NumPy.
   Giữ thứ tự cộng để các ứng viên có điểm rất sát nhau không đổi thứ tự. */
static float pair_sum(const float *x, Py_ssize_t n)
{
    if (n < 8) {
        float result = -0.0f;
        for (Py_ssize_t i = 0; i < n; ++i) result += x[i];
        return result;
    }
    if (n > 128) {
        Py_ssize_t m = (n/2) & ~(Py_ssize_t)7;
        return pair_sum(x, m) + pair_sum(x+m, n-m);
    }
    float acc[8];
    memcpy(acc, x, sizeof(acc));
    Py_ssize_t i = 8;
    for (; i <= n-8; i += 8)
        for (int j = 0; j < 8; ++j) acc[j] += x[i+j];
    float result = ((acc[0]+acc[1])+(acc[2]+acc[3])) +
                   ((acc[4]+acc[5])+(acc[6]+acc[7]));
    for (; i < n; ++i) result += x[i];
    return result;
}

static PyObject *score(PyObject *self, PyObject *args)
{
    PyObject *objs[5], *out = NULL;
    Py_buffer v[5] = {{0}};
    float *scratch = NULL;
    if (!PyArg_ParseTuple(args, "OOOOO", &objs[0], &objs[1], &objs[2], &objs[3], &objs[4]))
        return NULL;
    if (!borrow(objs[0], &v[0], "f", 2, sizeof(float))) goto cleanup;
    for (int k = 1; k < 5; ++k)
        if (!borrow(objs[k], &v[k], "ilqn", k == 1 ? 2 : 1, sizeof(Py_ssize_t))) goto cleanup;
    Py_ssize_t count = v[2].shape[0], n = v[1].shape[1], angles = v[1].shape[0];
    Py_ssize_t height = v[0].shape[0], width = v[0].shape[1], cells = v[0].len/sizeof(float);
    if (n < 1 || n > 65536 || width < 1 || height < 1 || count > PY_SSIZE_T_MAX/sizeof(double) ||
        v[3].shape[0] != count || v[4].shape[0] != count) {
        PyErr_SetString(PyExc_ValueError, "C1: sai kich thuoc bien doi");
        goto cleanup;
    }
    out = PyBytes_FromStringAndSize(NULL, count*sizeof(double));
    if (!out) goto cleanup;
    scratch = PyMem_Malloc(n*sizeof(float));
    if (!scratch) {
        Py_CLEAR(out);
        PyErr_NoMemory();
        goto cleanup;
    }
    const float *map = v[0].buf;
    const Py_ssize_t *base = v[1].buf, *k = v[2].buf, *dx = v[3].buf, *dy = v[4].buf;
    char *dst = PyBytes_AS_STRING(out);
    int bad = 0;
    Py_BEGIN_ALLOW_THREADS
    for (Py_ssize_t i = 0; i < count; ++i) {
        if (k[i] < 0 || k[i] >= angles || dx[i] <= -width || dx[i] >= width ||
            dy[i] <= -height || dy[i] >= height) { bad = 1; break; }
        const Py_ssize_t *row = base + k[i]*n;
        Py_ssize_t shift = dy[i]*width + dx[i];
        for (Py_ssize_t j = 0; j < n; ++j) {
            size_t at = (size_t)row[j] + (size_t)shift;
            if (at >= (size_t)cells) { bad = 1; break; }
            scratch[j] = map[at];
        }
        if (bad) break;
        double result = pair_sum(scratch, n);
        memcpy(dst+i*sizeof(double), &result, sizeof(double));
    }
    Py_END_ALLOW_THREADS
    if (bad) {
        Py_CLEAR(out);
        PyErr_SetString(PyExc_IndexError, "C1: chi so ngoai luoi");
    }
cleanup:
    PyMem_Free(scratch);
    for (int j = 0; j < 5; ++j) if (v[j].obj) PyBuffer_Release(&v[j]);
    return out;
}

/* Một lượt đọc bốn ô lân cận cho cả khoảng cách và hai đạo hàm. */
static PyObject *interpolate(PyObject *self, PyObject *args)
{
    PyObject *m, *xx, *yy, *out = NULL;
    Py_buffer v[3] = {{0}};
    double x0, y0, res, outside;
    if (!PyArg_ParseTuple(args,"OOOdddd",&m,&xx,&yy,&x0,&y0,&res,&outside)) return NULL;
    if (!borrow(m,&v[0],"d",2,sizeof(double)) || !borrow(xx,&v[1],"d",1,sizeof(double))
        || !borrow(yy,&v[2],"d",1,sizeof(double))) goto cleanup;
    Py_ssize_t n = v[1].shape[0], h = v[0].shape[0], w = v[0].shape[1];
    if (n != v[2].shape[0] || n > PY_SSIZE_T_MAX/25 || !(res > 0.) || h < 2 || w < 2) {
        PyErr_SetString(PyExc_ValueError, "C1: sai kich thuoc noi suy");
        goto cleanup;
    }
    out = PyByteArray_FromStringAndSize(NULL, n*25);
    if (!out) goto cleanup;
    const double *map = v[0].buf, *x = v[1].buf, *y = v[2].buf;
    char *dst = PyByteArray_AS_STRING(out);
    Py_BEGIN_ALLOW_THREADS
    for (Py_ssize_t i = 0; i < n; ++i) {
        double u = (x[i]-x0)/res - .5, t = (y[i]-y0)/res - .5;
        double d = outside, gx = 0., gy = 0.;
        int valid = u >= 0. && u < w-1 && t >= 0. && t < h-1;
        if (valid) {
            Py_ssize_t c = (Py_ssize_t)u, r = (Py_ssize_t)t;
            const double *a = map + r*w + c;
            double p = u-c, q = t-r;
            d = (1.-q)*((1.-p)*a[0]+p*a[1]) + q*((1.-p)*a[w]+p*a[w+1]);
            gx = ((1.-q)*(a[1]-a[0]) + q*(a[w+1]-a[w]))/res;
            gy = ((1.-p)*(a[w]-a[0]) + p*(a[w+1]-a[1]))/res;
        }
        memcpy(dst+8*i, &d, 8);
        memcpy(dst+8*(n+i), &gx, 8);
        memcpy(dst+8*(2*n+i), &gy, 8);
        dst[24*n+i] = (char)valid;
    }
    Py_END_ALLOW_THREADS
cleanup:
    for (int j=0; j<3; ++j) if (v[j].obj) PyBuffer_Release(&v[j]);
    return out;
}

/* Đi xuống tháp từ tối đa 32 đỉnh, chọn con có điểm cao nhất.
   Trả cận dưới và số lần chấm. Phần cắt nhánh và kiểm đỉnh phụ
   giữ ở search(). Mượn bảng bất biến trong đúng một lần gọi. */
static PyObject *descend(PyObject *self, PyObject *args)
{
    PyObject *tables, *objs[4], *out = NULL;
    Py_buffer v[4] = {{0}}, maps[7] = {{0}};
    Py_ssize_t wx, wy, levels, count, n, width, height, cells;
    Py_ssize_t checked = 0;
    int bad = 0;
    float *scratch = NULL;
    double best = -INFINITY;
    if (!PyArg_ParseTuple(args,"O!OOOOnn",&PyList_Type,&tables,&objs[0],&objs[1],&objs[2],&objs[3],&wx,&wy))
        return NULL;
    levels = PyList_GET_SIZE(tables);
    if (levels < 1 || levels > 7) goto invalid;
    for (int i=0; i<4; ++i)
        if (!borrow(objs[i], &v[i], "ilqn", i ? 1 : 2, sizeof(Py_ssize_t))) goto cleanup;
    count = v[1].shape[0];
    n = v[0].shape[1];
    if (count < 1 || count > 32 || v[2].shape[0] != count || v[3].shape[0] != count ||
        !n || n > 65536 || wx < 0 || wy < 0) goto invalid;
    for (int i=0; i<levels; ++i) {
        if (!borrow(PyList_GET_ITEM(tables,i), &maps[i], "f", 2, sizeof(float))) goto cleanup;
        if (maps[i].shape[1] != maps[0].shape[1] || maps[i].shape[0] != maps[0].shape[0]) goto invalid;
    }
    width = maps[0].shape[1];
    height = maps[0].shape[0];
    cells = maps[0].len / sizeof(float);
    if (wx >= width || wy >= height) goto invalid;
    scratch = PyMem_Malloc(n*sizeof(float));
    if (!scratch) { PyErr_NoMemory(); goto cleanup; }
    Py_BEGIN_ALLOW_THREADS
    for (Py_ssize_t i=0; i<count && !bad; ++i) {
        Py_ssize_t k = ((const Py_ssize_t *)v[1].buf)[i];
        Py_ssize_t x = ((const Py_ssize_t *)v[2].buf)[i];
        Py_ssize_t y = ((const Py_ssize_t *)v[3].buf)[i];
        if (k < 0 || k >= v[0].shape[0] || x < -wx || x > wx || y < -wy || y > wy) { bad=1; break; }
        const Py_ssize_t *row = (const Py_ssize_t *)v[0].buf + k*n;
        double score_best = -INFINITY;
        for (int level=(int)levels-1; level>=0 && !bad; --level) {
            Py_ssize_t h = 1 << level, bx=x, by=y;
            const float *map = (const float *)maps[level].buf;
            score_best = -INFINITY;
            for (int child=0; child<4; ++child) {
                Py_ssize_t cx=x+((child&1)?h:0), cy=y+((child&2)?h:0);
                if (cx>wx || cy>wy) continue;
                Py_ssize_t shift = cy*width + cx;
                for (Py_ssize_t j=0; j<n; ++j) {
                    size_t at = (size_t)row[j] + (size_t)shift;
                    if (at >= (size_t)cells) { bad=1; break; }
                    scratch[j] = map[at];
                }
                if (bad) break;
                double value = pair_sum(scratch,n);
                ++checked;
                if (value > score_best) { score_best=value; bx=cx; by=cy; }
            }
            x=bx; y=by;
        }
        if (score_best>best) best=score_best;
    }
    Py_END_ALLOW_THREADS
    if (bad) goto invalid;
    out = Py_BuildValue("dn",best,checked);
    goto cleanup;
invalid:
    PyErr_SetString(PyExc_ValueError,"C1: kich thuoc hoac chi so nhanh khong hop le");
cleanup:
    PyMem_Free(scratch);
    for (int i=0; i<4; ++i) if (v[i].obj) PyBuffer_Release(&v[i]);
    for (int i=0; i<7; ++i) if (maps[i].obj) PyBuffer_Release(&maps[i]);
    return out;
}

static PyMethodDef methods[] = {
    {"descend", descend, METH_VARARGS, "Tim can duoi cua phep khop C1."},
    {"score", score, METH_VARARGS, "Chấm điểm ứng viên C1."},
    {"interpolate", interpolate, METH_VARARGS, "Nội suy lưới khoảng cách."},
    {NULL, NULL, 0, NULL}
};
static struct PyModuleDef module = {PyModuleDef_HEAD_INIT, "_c1_native", NULL, -1, methods};
PyMODINIT_FUNC PyInit__c1_native(void) { return PyModule_Create(&module); }
