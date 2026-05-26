import machine, time

throttle = machine.ADC(26)
brake = machine.ADC(27)

while True:
    t_val = throttle.read_u16()
    b_val = brake.read_u16()
    print(t_val, b_val)
    time.sleep_ms(10)
