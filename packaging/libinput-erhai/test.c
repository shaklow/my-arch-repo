// SPDX-License-Identifier: MIT
#include <assert.h>
#include <math.h>
#include <stdbool.h>
typedef int usec_t;
struct normalized_coords { double x,y; };
struct device_float_coords { double x,y; };
struct tp_touch { struct { int x,y; } point; bool active; };
struct tp_dispatch {
 struct device { int base; bool is_suspended; } *device;
 struct { bool enabled; struct timer { int expire; } timer; } erhai;
 struct { bool enabled,drag_enabled,suspended; int state,buttons_pressed;
          struct { int left,right,top,bottom; } edges; } tap;
 struct { int state; } buttons;
 struct { bool keyboard_active; } dwt;
 struct { bool trackpoint_active; } palm;
 struct { double x_scale_coeff, y_scale_coeff; } accel;
 int nfingers_down;
 struct tp_touch finger;
};
#define bit(n) (1 << (n))
#define TAP_STATE_1FGTAP_DRAGGING 1
#define tp_for_each_touch(tp,t) for (t=&(tp)->finger; t; t=0)
#define tp_touch_active(tp,t) ((t)->active)
#define tp_scale_to_xaxis(tp,v) (v)
#define usec_is_zero(t) (!(t))
#define usec_from_millis(t) ((t)*1000)
#define usec_add(a,b) ((a)+(b))
#define libinput_timer_set(t,v) ((t)->expire=(v))
#define libinput_timer_cancel(t) ((t)->expire=0)
static struct normalized_coords last;
static int count;
#define pointer_notify_motion(d,t,v,u) do { last=*(v); (void)(u); count++; } while (0)
#include "edge.inc"

int main(void) {
 struct device dev={0};
 struct tp_dispatch tp={
  .device=&dev,.erhai.enabled=true,.tap={true,true,false,1,2,{50,950,50,550}},
  .nfingers_down=1,.accel={1,1},.finger={{500,300},true}
 };
 tp_edge_update(&tp,0);
 assert(!tp.erhai.timer.expire);
 tp.finger.point.x=960;
 tp_edge_update(&tp,0);
 tp_edge_update(&tp,65000);
 assert(tp.erhai.timer.expire==120000);
 tp_edge_tick(120000,&tp);
 assert(last.x>0 && last.y==0 && tp.erhai.timer.expire==128000);
 double slow=last.x;
 tp.finger.point.x=1000;
 tp_edge_tick(128000,&tp);
 assert(last.x>slow && last.x<=7);
 tp.finger.point.y=0;
 tp_edge_tick(136000,&tp);
 assert(last.x>0 && last.y<0 && hypot(last.x,last.y)<=7.00001);
 tp.finger.point.x=0; tp.finger.point.y=600;
 tp_edge_tick(144000,&tp);
 assert(last.x<0 && last.y>0);
 tp.finger.point.x=500; tp.finger.point.y=300;
 tp_edge_update(&tp,145000);
 assert(!tp.erhai.timer.expire);
 tp.finger.point.x=0;
#define BLOCK(field,value) do { \
 struct tp_dispatch tmp=tp; tmp.field=value; \
 tp_edge_update(&tmp,0); tp_edge_tick(120000,&tmp); \
 assert(!tmp.erhai.timer.expire && count==4); } while (0)
 BLOCK(erhai.enabled,false); BLOCK(tap.state,0); BLOCK(tap.buttons_pressed,0);
 BLOCK(tap.drag_enabled,false); BLOCK(tap.enabled,false); BLOCK(tap.suspended,true);
 BLOCK(buttons.state,1); BLOCK(nfingers_down,0); BLOCK(nfingers_down,2);
 BLOCK(finger.active,false); BLOCK(dwt.keyboard_active,true);
 BLOCK(palm.trackpoint_active,true); BLOCK(device->is_suspended,true);
}
