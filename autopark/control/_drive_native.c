/* Phần tính thuần của vòng điều khiển. Đơn vị m, s, rad và phần dải ga.
   Không mở cổng, không giữ trạng thái, không tự phát lệnh. */
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <math.h>

static double bound(double x, double low, double high) {
    return x < low ? low : x > high ? high : x;
}

static int finite_inputs(const double *x, int n) {
    for (int i=0; i<n; ++i) {
        if (!isfinite(x[i])) {
            PyErr_SetString(PyExc_ValueError, "FSD: gia tri dieu khien khong huu han");
            return 0;
        }
    }
    return 1;
}

/* Tính tốc độ tối đa còn hãm được và lệnh ga bám cơ sở. */
static PyObject *throttle(PyObject *self, PyObject *args) {
    double a[9];
    if (!PyArg_ParseTuple(args, "ddddddddd", &a[0],&a[1],&a[2],&a[3],&a[4],&a[5],&a[6],&a[7],&a[8])
            || !finite_inputs(a,9)) return NULL;
    const double left=a[0], stop=a[1], decel=a[2], delay=a[3];
    const double target=a[4], cap=a[5], ff=a[6], kp=a[7];
    if (cap<=0. || decel<=0. || delay<0.) {
        PyErr_SetString(PyExc_ValueError,"FSD: gioi han toc do khong hop le");
        return NULL;
    }
    const double reserve=decel*delay;
    const double safe=sqrt(reserve*reserve + 2.*decel*fmax(0.,left-stop))-reserve;
    const double demand=fmin(fabs(target),fmin(cap,safe));
    const double base=ff*(.78 + .22*fmin(1.,safe/cap)) + kp*(demand-a[8]);
    return Py_BuildValue("(ddd)",safe,demand,base);
}

static PyObject *steer(PyObject *self, PyObject *args) {
    double a[9];
    if (!PyArg_ParseTuple(args,"ddddddddd",&a[0],&a[1],&a[2],&a[3],&a[4],&a[5],&a[6],&a[7],&a[8])
            || !finite_inputs(a,9)) return NULL;
    const double v=a[6]+a[7], cap=a[8];
    if (v<=0. || cap<=0.) {
        PyErr_SetString(PyExc_ValueError,"FSD: gioi han lai khong hop le");
        return NULL;
    }
    const double request=a[0]+a[1]*a[2]*a[3]-atan(a[4]*a[5]/v);
    return PyFloat_FromDouble(bound(request,-cap,cap));
}

/* Mỗi lần gọi chỉ cho phép tối đa một bước servo 20 ms. */
static PyObject *slew(PyObject *self, PyObject *args) {
    double a[4];
    if (!PyArg_ParseTuple(args,"dddd",&a[0],&a[1],&a[2],&a[3]) || !finite_inputs(a,4)) return NULL;
    const double step=fmax(0.,a[2])*bound(a[3],0.,.02);
    return PyFloat_FromDouble(a[0]+bound(a[1]-a[0],-step,step));
}

static PyMethodDef methods[] = {
    {"throttle", throttle, METH_VARARGS, "Tính tốc độ hãm và ga nền."},
    {"steer", steer, METH_VARARGS, "Tính góc bám đường."},
    {"slew", slew, METH_VARARGS, "Giới hạn bước lái."},
    {NULL,NULL,0,NULL}
};
static struct PyModuleDef module = {PyModuleDef_HEAD_INIT,"_drive_native",NULL,-1,methods};
PyMODINIT_FUNC PyInit__drive_native(void) { return PyModule_Create(&module); }
