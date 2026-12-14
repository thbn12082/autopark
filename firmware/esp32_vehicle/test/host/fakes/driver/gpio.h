#pragma once
using gpio_num_t=int;
inline int fake_level=0;
inline int gpio_get_level(gpio_num_t){return fake_level;}
