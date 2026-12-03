# 立创·梁山派「天空星」STM32F407VET6 青春版

## 初学者完整使用手册、引脚速查与避坑指南

这是开发板能力参考，不是 CAR 接线表。装车先查[项目接口速查](../交接文档.md)与[F407 实际 IOC](../F407Project/F407Project.ioc)，再用本手册辨认板上位置。CAN1 PD0/PD1、ESP USART1 PB6/PB7、无线选择 PB0 和复位 PB1 已被项目使用；其他复用方案也不能视为空闲。

> 适用对象：第一次从 STM32F103 等较简单平台转到 STM32F407，或第一次使用「天空星」STM32F407VET6 开发板的人。  
> 适用板卡：立创开发板 / 梁山派·天空星，**STM32F407VET6 青春版**。  
> 资料依据：你提供的《STM32F4xx参考手册》《STM32F407数据手册》《天空星开发板原理图》《天空星引脚分配图》《天空星产品资料》和板背面丝印图。  
>
> 文中标记：
> - **【资料】**：直接来自你给的原理图、数据手册、参考手册或产品资料。
> - **【实践】**：结合 STM32 常规工程经验整理出的使用建议。
> - **【危险/注意】**：很容易烧板、烧外设、导致下载失败或调试异常的点。

---

# 目录

1. [先搞清楚：你买的到底是什么](#1-先搞清楚你买的到底是什么)
2. [这块板上有什么](#2-这块板上有什么)
3. [第一次上电：最安全的接法](#3-第一次上电最安全的接法)
4. [STM32F407 和 F103 最明显的区别](#4-stm32f407-和-f103-最明显的区别)
5. [Keil / CubeMX 建工程时最重要的设置](#5-keil--cubemx-建工程时最重要的设置)
6. [三个按键、用户 LED 和启动模式](#6-三个按键用户-led-和启动模式)
7. [下载、调试、DFU 到底怎么用](#7-下载调试dfu-到底怎么用)
8. [先学会看板子丝印：C09、D03 是什么意思](#8-先学会看板子丝印c09d03-是什么意思)
9. [板子两侧排针物理位置速查](#9-板子两侧排针物理位置速查)
10. [所有重要引脚功能总表](#10-所有重要引脚功能总表)
11. [按功能反查：我要 UART / CAN / PWM 应该用哪些脚](#11-按功能反查我要-uart--can--pwm-应该用哪些脚)
12. [板载资源占用了哪些引脚](#12-板载资源占用了哪些引脚)
13. [ADC、DAC 与三路参考电压怎么理解](#13-adcdac-与三路参考电压怎么理解)
14. [定时器、PWM、编码器最容易踩的坑](#14-定时器pwm编码器最容易踩的坑)
15. [CAN 使用注意事项](#15-can-使用注意事项)
16. [UART / I2C / SPI 使用技巧](#16-uart--i2c--spi-使用技巧)
17. [DMA 与内存：F407 很重要但很容易忽略的一坑](#17-dma-与内存f407-很重要但很容易忽略的一坑)
18. [TF 卡、SPI Flash、RTC：青春版到底少了什么](#18-tf-卡spi-flashrtc青春版到底少了什么)
19. [USB 使用注意事项](#19-usb-使用注意事项)
20. [GPIO 电压、电流和 5V 容忍问题](#20-gpio-电压电流和-5v-容忍问题)
21. [推荐的“不会互相打架”的常用引脚组合](#21-推荐的不会互相打架的常用引脚组合)
22. [常见故障排查表](#22-常见故障排查表)
23. [建议你的学习顺序](#23-建议你的学习顺序)
24. [资料页码索引](#24-资料页码索引)

---

# 1. 先搞清楚：你买的到底是什么

你这块板的主控型号是：

**STM32F407VET6**

这个型号不是一串随便的字母，可以拆开看：

| 字段 | 含义 |
|---|---|
| STM32 | ST 的 32 位 ARM MCU |
| F | 通用型 STM32F 系列 |
| 407 | F4 系列中的 STM32F407 |
| V | **100 引脚** |
| E | **512 KB Flash** |
| T | **LQFP 封装** |
| 6 | 工业温度等级，典型范围 -40 ~ 85 ℃ |

【资料】STM32F407 的 CPU 是 **ARM Cortex-M4 + 单精度 FPU**，最高主频 **168 MHz**。  
这和你以前常见的 STM32F103C8T6 最大的体感区别是：F407 不只是“快一点”，而是外设数量、定时器、DMA、CAN、USB、SDIO、ADC、存储结构都复杂了一个等级。

### 这颗 STM32F407VET6 的核心资源

- CPU：Cortex-M4，带 FPU、DSP 指令
- 主频：最高 168 MHz
- Flash：**512 KB**
- SRAM：
  - SRAM1：112 KB
  - SRAM2：16 KB
  - CCM RAM：64 KB
  - Backup SRAM：4 KB
- ADC：3 个 12 位 ADC
- DAC：2 路 12 位 DAC
- CAN：2 路 bxCAN
- UART/USART：最多 6 路
- SPI：3 路
- I2C：3 路
- SDIO
- USB OTG FS + USB OTG HS 控制器
- 以太网 MAC
- DCMI 摄像头接口
- 大量定时器，可做 PWM、编码器、输入捕获等

> **【注意】“VET6”不是 1 MB Flash。**
>
> `E = 512 KB`；如果是 `VGT6`，`G` 才代表 1 MB Flash。  
> 很多网上 F407 工程默认按 1 MB 配链接脚本，直接照抄到 VET6 上会给以后埋雷。

---

# 2. 这块板上有什么

根据你给的产品资料和原理图，这块天空星板上主要有：

- STM32F407VET6 主控
- 8 MHz 外部高速晶振 HSE
- 32.768 kHz 低速晶振位置
- Type-C USB Device 接口
- TF / MicroSD 卡槽
- SPI Flash 焊盘
- 用户按键 KEY
- 复位按键 RST
- BOOT0 / DFU 按键
- 用户 LED
- 电源 LED
- SWD / SWO / USART1 调试接口
- 两侧大量 GPIO 排针
- 三种 ADC 参考电压方案的选择电路
- RTC 备份电池焊盘
- USB ESD / 过流 / 防反接等保护电路

## 2.1 青春版特别要注意

【资料】产品对比资料明确显示，青春版不是“高配版所有元件都焊好了”。

你手上的青春版重点注意：

| 项目 | 青春版情况 | 对你意味着什么 |
|---|---|---|
| 主控 | STM32F407VET6 | 512 KB Flash |
| SPI Flash | **默认不贴** | 不能直接运行 W25Qxx 示例，除非自己补焊 |
| TF 卡槽 | 有 | 可用 SDIO |
| TF ESD 防护 | **青春版不贴** | 插拔、静电环境要更小心 |
| 32.768 kHz LSE | **青春版不贴** | RTC 默认不能直接依赖外部 32.768 kHz 晶振 |
| 高精度参考电压芯片 | **青春版不贴** | ADC 默认通常还是使用板内 3.3V/VDDA 参考路径 |
| RTC 电池 | 不贴 | 断主电后 RTC 默认不能靠电池维持 |
| 排针 | 部分版本可能不焊/不附 | 以你实际收到的板为准 |

> **最常见的误会：**
>
> 原理图上画了一个元件 ≠ 你这块青春版实物一定焊了这个元件。  
> 原理图中还会使用 `(N)`、`不贴`、`选贴` 标记。

---

# 3. 第一次上电：最安全的接法

## 3.1 最推荐：直接用 Type-C 给板子供电

板上的 Type-C USB Device 口带入 5V，然后经过板载电源部分得到 3.3V。

【资料】原理图中 USB 5V 路径含有：

- USB ESD 保护
- 钳位/过压相关保护
- 500 mA 保险器件
- 防反接设计
- LDO 3.3V 稳压

对于初学阶段：

> **优先用 USB Type-C 给板供电，最省事。**

---

## 3.2 5V0、3V3、GND 分别是什么

### 5V0

这是板子的 **5V 电源轨**。

可理解为：

> “板子 LDO 前面的电源”。

不要把它当普通 GPIO。

### 3V3

这是板子的 **3.3V 电源轨**。

可用于给一些低功耗 3.3V 传感器模块供电。

### GND

数字地。

所有 TTL 串口、CAN 收发器、传感器等，如果没有隔离，一般都需要和开发板 **共地**。

### AGND

模拟地，主要给 ADC / DAC / 参考电压等模拟电路使用。

板上设计中数字地和模拟地做了单点连接。

---

## 3.3 不建议初学者直接从 3V3 脚反向给板供电

【实践】如果你从 3V3 引脚直接灌入外部 3.3V，相当于绕过了板上的部分稳压/保护路径。

不是绝对不能做，而是：

> **你必须确认外部 3.3V 足够稳定，而且没有同时从 USB、5V 等路径反向顶电。**

初学阶段不要折腾多路电源并联。

---

## 3.4 千万别这样供电

### ❌ 24V 接 5V0

直接烧板。

### ❌ 电机电源接 3V3

直接烧板或造成严重掉压。

### ❌ 舵机、继电器、电机直接由 GPIO 供电

GPIO 是“控制信号”，不是“动力电源”。

### ❌ 同时拿两个稳压模块往 3V3 总线上硬顶

两个稳压器互相打架，存在回灌风险。

---

# 4. STM32F407 和 F103 最明显的区别

如果你以前主要用 STM32F103，可以先记住以下几条。

## 4.1 时钟树复杂很多

F407 最高：

- SYSCLK / HCLK：168 MHz
- APB1：最高 42 MHz
- APB2：最高 84 MHz

常见标准配置：

```text
HSE = 8 MHz

PLL_M = 8
PLL_N = 336
PLL_P = 2
PLL_Q = 7

PLL 输入 = 8 / 8 = 1 MHz
SYSCLK   = 1 × 336 / 2 = 168 MHz
PLL48    = 1 × 336 / 7 = 48 MHz
```

于是常见总线配置：

```text
AHB  = 168 MHz
APB1 = 42 MHz   （AHB / 4）
APB2 = 84 MHz   （AHB / 2）
```

USB、SDIO、RNG 这类外设对 **48 MHz 时钟** 很敏感。

---

## 4.2 定时器时钟不是简单等于 APB 时钟

这是 F4 初学者非常经典的一坑。

当 APB 预分频器不为 1 时：

```text
定时器时钟 = 2 × APB 外设时钟
```

所以常见 168 MHz 配置下：

```text
APB1 = 42 MHz
APB1 上的 TIM2/3/4/5... 计数时钟通常可到 84 MHz

APB2 = 84 MHz
APB2 上的 TIM1/TIM8... 计数时钟通常可到 168 MHz
```

### 这会导致什么？

你如果计算 PWM：

```text
PWM频率 = TimerClock / ((PSC + 1) × (ARR + 1))
```

却误把 TIM4 时钟写成 42 MHz：

> PWM 频率会整整差 2 倍。

---

## 4.3 F407 的 GPIO 没有 F103 那种 AFIO 重映射思路

F407 主要通过：

```text
GPIOx_AFRL
GPIOx_AFRH
```

选择每个引脚的 Alternate Function（AF0 ~ AF15）。

在 CubeMX 里你会看到：

```text
PA2 -> USART2_TX
PA6 -> TIM3_CH1
PB8 -> CAN1_RX
```

这本质上是在帮你选择相应的 AF。

---

## 4.4 F407 有 CCM RAM

64 KB CCM RAM 很快，CPU 访问方便。

但有一个极重要限制：

> **DMA 不能直接访问 CCM RAM。**

原因是参考手册明确说明 CCM 不属于主 Bus Matrix，只能由 CPU 访问。

因此：

- DMA ADC 缓冲区：不要放 CCM
- UART DMA 缓冲区：不要放 CCM
- SPI DMA 缓冲区：不要放 CCM
- SDIO DMA 缓冲区：不要放 CCM

这类缓冲区优先放 SRAM1 / SRAM2。

---

# 5. Keil / CubeMX 建工程时最重要的设置

## 5.1 MCU 一定选对

建议在 CubeMX / CubeIDE 中选择：

```text
STM32F407VETx
```

如果 Keil 里直接选芯片：

```text
STM32F407VE
```

或对应 STM32F407VET6。

不要选成：

```text
STM32F407VG
```

因为 VG 是 1 MB Flash，VE 是 512 KB。

---

## 5.2 外部高速晶振 HSE 选 8 MHz

【资料】天空星原理图中 HSE 为 **8 MHz**。

CubeMX：

```text
System Core
  └─ RCC
      └─ High Speed Clock (HSE)
           -> Crystal/Ceramic Resonator
```

再去 Clock Configuration 配 168 MHz。

---

## 5.3 青春版不要默认认为有 32.768 kHz LSE

产品资料注明：

> 青春版低速高精度晶振不贴。

所以如果你在 CubeMX 里直接：

```text
LSE = Crystal/Ceramic Resonator
RTC = LSE
```

而实物又没补焊晶振：

> RTC 很可能不走。

初学阶段可以：

- RTC 暂时用 LSI
- 或以后自己补焊 32.768 kHz 晶振及匹配器件

---

## 5.4 调试模式建议选 Serial Wire

CubeMX：

```text
System Core
  └─ SYS
      └─ Debug
           -> Serial Wire
```

这样保留：

```text
PA13 = SWDIO
PA14 = SWCLK
```

同时比 Full JTAG 少占很多引脚。

---

## 5.5 不要一上来把 PA13 / PA14 当普通 GPIO

这两个脚是你救命的 SWD 下载口。

如果刚开始就把 SWD 关了，然后程序又写错：

> 你可能会遇到 ST-Link 突然连不上。

初学阶段：

**PA13、PA14 永远先留给下载调试。**

---

# 6. 三个按键、用户 LED 和启动模式

天空星板顶端有三个按钮。

## 6.1 RST：复位键

连接：

```text
NRST
```

【资料】NRST 有上拉，按下时拉低。

即：

```text
不按：高
按下：低 -> MCU 复位
```

---

## 6.2 KEY：用户按键

连接：

```text
PA0 / WKUP
```

原理图中 PA0 有下拉，按钮按下连接到 3.3V。

所以：

```text
松开 KEY：PA0 ≈ 0
按下 KEY：PA0 ≈ 1
```

也就是 **高电平有效**。

### 重要冲突

PA0 同时还能做：

- ADC123_IN0
- TIM5_CH1
- TIM2_CH1/ETR
- UART4_TX
- ETH_MII_CRS
- WKUP

所以当你拿 PA0 做其他用途时，别忘了：

> 板上的按键电路仍然物理连接在 PA0 上。

---

## 6.3 BOOT0：DFU / 启动模式按钮

BOOT0 是专门的启动配置脚。

板上有下拉。

正常不按：

```text
BOOT0 = 0
```

系统从用户 Flash 启动。

按下：

```text
BOOT0 = 1
```

再结合 BOOT1 决定启动位置。

---

## 6.4 PB2：用户 LED + BOOT1

这是这块板非常有特色、也非常容易忘的一点：

```text
PB2 = BOOT1
同时连接用户 LED
```

原理图显示：

- PB2 有 10 kΩ 下拉
- PB2 通过 LED + 2 kΩ 接地

因此作为用户 LED 时可理解为：

```text
PB2 输出高 -> LED 亮
PB2 输出低 -> LED 灭
```

### 为什么又叫 BOOT1？

STM32F407 启动时会采样：

```text
BOOT0
BOOT1
```

采样完成后 PB2 就可以恢复作为普通 GPIO 使用。

---

## 6.5 F407 启动模式表

| BOOT1 | BOOT0 | 启动位置 |
|---:|---:|---|
| X | 0 | Main Flash |
| 0 | 1 | System Memory |
| 1 | 1 | Embedded SRAM |

因为天空星 PB2 默认下拉：

```text
BOOT1 ≈ 0
```

所以按住 BOOT0 再复位，通常就是：

```text
BOOT1 = 0
BOOT0 = 1
-> System Memory
```

也就是进入 ST 固化的系统 Bootloader。

---

# 7. 下载、调试、DFU 到底怎么用

## 7.1 这块 Type-C 不是板载 ST-Link

这是非常重要的一句话：

> **天空星板上的 Type-C 是 USB DEVICE 接口，不是“自带下载器”。**

板上 SWD 调试接口和 USB Device 是两套东西。

正常 Keil 在线调试最推荐：

```text
外部 ST-Link
  SWDIO -> PA13 / SWDIO
  SWCLK -> PA14 / SWCLK
  GND   -> GND
  NRST  -> NRST（建议接）
```

板子自己可以由 Type-C 供电。

---

## 7.2 多电源调试时的建议

【实践】如果板子已经由 USB Type-C 供电：

- ST-Link 接 GND
- SWDIO
- SWCLK
- NRST
- 目标电压参考按你的 ST-Link 类型正确连接

不要不加判断地让：

```text
USB 5V
ST-Link 5V
其他 5V 模块
```

全部同时作为电源输出硬并联。

---

## 7.3 DFU 怎么进

参考手册明确指出 STM32F407 系统 Bootloader 支持：

- USART1
- USART3
- CAN2
- USB OTG FS，Device DFU

而天空星 Type-C USB FS 使用：

```text
PA11 = USB_FS_DM
PA12 = USB_FS_DP
```

一种常用进入方法：

1. 按住 **BOOT0**
2. 按一下 **RST**
3. 松开 RST
4. 松开 BOOT0
5. MCU 从 System Memory 启动
6. PC 通过 USB 尝试识别 DFU 设备

刷完后：

1. 不按 BOOT0
2. 再按 RST
3. 重新从 Main Flash 启动

---

# 8. 先学会看板子丝印：C09、D03 是什么意思

板背面为了省空间，没有完整写：

```text
PC9
PD3
```

而是写：

```text
C09
D03
```

对应规则非常简单：

```text
A08 = PA8
B06 = PB6
C12 = PC12
D03 = PD3
E15 = PE15
```

所以看到：

```text
C09|D03
```

就是：

```text
PC9 | PD3
```

不是新的命名体系。

---

# 9. 板子两侧排针物理位置速查

以下按你提供的板背面丝印图，从上往下抄成文字版。

## 9.1 左侧排针，从上往下

```text
PC9   | PD3
PC12  | PC8
PC11  | PD2
PC13  | PC10
PE5   | PE6
PE3   | PE4
PC0   | PE2
PC2   | PC1
PE1   | PC3
PB9   | PE0
PB7   | PB8
PB5   | PB6
BAT   | PB4
PD6   | PD7
PD4   | PD5
PD0   | PD1
PA8   | PA15
PC7   | PC6
3V3   | GND
5V0   | GND
```

---

## 9.2 右侧排针，从上往下

```text
REF   | PA2
PA1   | PA0
PA3   | PA4
PA5   | PA6
PA7   | PC4
PC5   | PB0
PB1   | PE7
PE8   | PE9
PE10  | PE11
PE12  | PE13
PE14  | PE15
PB11  | PB10
PB12  | PB13
PB14  | PB15
PD8   | PD9
PD10  | PD11
PD12  | PD13
PD14  | PD15
3V3   | AGND
5V0   | GND
```

### BAT 是什么？

不是主电源。

它对应 RTC / VBAT 备份电源路径。

### REF 是什么？

是外部 ADC 参考电压选择相关引脚。

不是普通 GPIO。

---

# 10. 所有重要引脚功能总表

> **说明**
>
> 1. 一个 STM32 引脚往往能复用很多功能，但**同一时刻通常只能选择其中一种主要功能**。  
> 2. 下表优先列出：天空星引脚图中标出的功能 + STM32F407 数据手册中最常用的 AF。  
> 3. 数据手册里还有 FSMC、DCMI、EVENTOUT、以太网等更完整复用功能；初学阶段没必要一次背完。  
> 4. “推荐”只是为了降低资源冲突，不代表其他脚不能用。

---

## 10.1 Port A

| 引脚 | LQFP100脚号 | 常用功能 | 天空星板载关系 / 建议 |
|---|---:|---|---|
| PA0 | 23 | ADC123_IN0、TIM2_CH1/ETR、TIM5_CH1、UART4_TX、WKUP | **板载 KEY**，按下拉高；不建议当“完全干净”的模拟输入 |
| PA1 | 24 | ADC123_IN1、TIM2_CH2、TIM5_CH2、UART4_RX、ETH_RMII_REF_CLK | 很适合 ADC / 定时器 |
| PA2 | 25 | USART2_TX、ADC123_IN2、TIM2_CH3、TIM5_CH3、TIM9_CH1 | **很推荐做 USART2_TX** |
| PA3 | 26 | USART2_RX、ADC123_IN3、TIM2_CH4、TIM5_CH4、TIM9_CH2、ULPI_D0 | **很推荐做 USART2_RX** |
| PA4 | 29 | SPI1_NSS、SPI3_NSS、ADC12_IN4、DAC_OUT1、OTG_HS_SOF | 板上 SPI Flash CS 网络；青春版 Flash 不贴但仍要留意布线 |
| PA5 | 30 | SPI1_SCK、ADC12_IN5、DAC_OUT2、ULPI_CK | 板上 SPI Flash CLK |
| PA6 | 31 | SPI1_MISO、ADC12_IN6、TIM3_CH1、TIM13_CH1 | 板上 SPI Flash MISO |
| PA7 | 32 | SPI1_MOSI、ADC12_IN7、TIM3_CH2、TIM14_CH1 | 板上 SPI Flash MOSI |
| PA8 | 67 | TIM1_CH1、I2C3_SCL、MCO1、OTG_FS_SOF | 很适合高级定时器 PWM |
| PA9 | 68 | USART1_TX、TIM1_CH2、I2C3_SMBA | **调试排针 USART1_TX** |
| PA10 | 69 | USART1_RX、TIM1_CH3、OTG_FS_ID | **调试排针 USART1_RX** |
| PA11 | 70 | USB_OTG_FS_DM、CAN1_RX、TIM1_CH4、USART1_CTS | **板载 Type-C USB D-**，用 USB 时不要占 |
| PA12 | 71 | USB_OTG_FS_DP、CAN1_TX、TIM1_ETR、USART1_RTS | **板载 Type-C USB D+**，用 USB 时不要占 |
| PA13 | 72 | SWDIO / JTMS | **强烈建议永久留给 SWD 调试** |
| PA14 | 76 | SWCLK / JTCK | **强烈建议永久留给 SWD 调试** |
| PA15 | 77 | JTDI、TIM2_CH1/ETR、SPI1_NSS、SPI3_NSS、I2S3_WS | 设为 Serial Wire 后可释放 JTAG 占用，常用作 SPI CS |

---

## 10.2 Port B

| 引脚 | LQFP100脚号 | 常用功能 | 天空星板载关系 / 建议 |
|---|---:|---|---|
| PB0 | 35 | ADC12_IN8、TIM3_CH3、TIM1_CH2N、TIM8_CH2N | 很好用的 ADC/PWM 脚 |
| PB1 | 36 | ADC12_IN9、TIM3_CH4、TIM1_CH3N、TIM8_CH3N | 很好用的 ADC/PWM 脚 |
| PB2 | 37 | GPIO、BOOT1 | **板载用户 LED + BOOT1，默认有下拉** |
| PB3 | 89 | SWO/JTDO、SPI1_SCK、SPI3_SCK、TIM2_CH2 | 主要留作 SWO 调试更省心 |
| PB4 | 90 | NJTRST、SPI1_MISO、SPI3_MISO、TIM3_CH1 | 使用 Serial Wire 后通常可作为普通 AF/GPIO |
| PB5 | 91 | TIM3_CH2、CAN2_RX、SPI1_MOSI、SPI3_MOSI、I2S3_SD | CAN2 / SPI 都很方便 |
| PB6 | 92 | I2C1_SCL、TIM4_CH1、USART1_TX、CAN2_TX | 非常常用 |
| PB7 | 93 | I2C1_SDA、TIM4_CH2、USART1_RX | 非常常用 |
| PB8 | 95 | I2C1_SCL、CAN1_RX、TIM4_CH3、TIM10_CH1、SDIO_D4 | CAN1 / I2C1 可用 |
| PB9 | 96 | I2C1_SDA、CAN1_TX、TIM4_CH4、TIM11_CH1、SPI2_NSS、SDIO_D5 | CAN1 / I2C1 可用 |
| PB10 | 47 | I2C2_SCL、SPI2_SCK、USART3_TX、TIM2_CH3 | **推荐 I2C2 / USART3 / SPI2 时钟** |
| PB11 | 48 | I2C2_SDA、USART3_RX、TIM2_CH4、ETH_RMII_TX_EN | **推荐 I2C2 / USART3** |
| PB12 | 51 | SPI2_NSS、I2S2_WS、CAN2_RX、USART3_CK、ETH_RMII_TXD0、OTG_HS_ID | SPI2 CS / CAN2 RX |
| PB13 | 52 | SPI2_SCK、I2S2_CK、CAN2_TX、TIM1_CH1N、ETH_RMII_TXD1 | SPI2 CLK / CAN2 TX |
| PB14 | 53 | SPI2_MISO、TIM12_CH1、TIM1_CH2N、OTG_HS_DM | SPI2 MISO |
| PB15 | 54 | SPI2_MOSI、I2S2_SD、TIM12_CH2、TIM1_CH3N、OTG_HS_DP | SPI2 MOSI |

---

## 10.3 Port C

| 引脚 | LQFP100脚号 | 常用功能 | 天空星板载关系 / 建议 |
|---|---:|---|---|
| PC0 | 15 | ADC123_IN10、OTG_HS_ULPI_STP | **很推荐做模拟输入** |
| PC1 | 16 | ADC123_IN11、ETH_MDC | **很推荐做模拟输入** |
| PC2 | 17 | ADC123_IN12、SPI2_MISO、I2S2ext_SD、ETH_MII_TXD2、ULPI_DIR | ADC / SPI2 |
| PC3 | 18 | ADC123_IN13、SPI2_MOSI、I2S2_SD、ETH_MII_TX_CLK、ULPI_NXT | ADC / SPI2 |
| PC4 | 33 | ADC12_IN14、ETH_MII_RXD0 / RMII_RXD0 | 模拟输入很好用 |
| PC5 | 34 | ADC12_IN15、ETH_MII_RXD1 / RMII_RXD1 | 模拟输入很好用 |
| PC6 | 63 | USART6_TX、TIM3_CH1、TIM8_CH1、SDIO_D6、I2S2_MCK | PWM / USART6 |
| PC7 | 64 | USART6_RX、TIM3_CH2、TIM8_CH2、SDIO_D7、I2S3_MCK | PWM / USART6 |
| PC8 | 65 | SDIO_D0、TIM3_CH3、TIM8_CH3、USART6_CK | **板载 TF 卡 D0** |
| PC9 | 66 | SDIO_D1、TIM3_CH4、TIM8_CH4、I2C3_SDA、MCO2 | **板载 TF 卡 D1** |
| PC10 | 78 | SDIO_D2、SPI3_SCK、USART3_TX、UART4_TX、I2S3_CK | **板载 TF D2** |
| PC11 | 79 | SDIO_D3、SPI3_MISO、USART3_RX、UART4_RX、I2S3ext_SD | **板载 TF D3** |
| PC12 | 80 | SDIO_CK、SPI3_MOSI、UART5_TX、I2S3_SD、USART3_CK | **板载 TF CLK** |
| PC13 | 7 | GPIO、RTC/备份域相关功能 | **低驱动能力特殊脚**，别拿来大电流/高速翻转 |
| PC14 | 8 | OSC32_IN / LSE | 32.768 kHz 晶振脚，青春版低速晶振默认不贴 |
| PC15 | 9 | OSC32_OUT / LSE | 同上 |

### PC13 特别提醒

PC13/14/15 属于备份域相关引脚，数据手册对 PC13~PC15 的输出能力/速度有额外限制。

> **不要因为“它也是 GPIO”就拿 PC13 去直接大电流驱 LED、蜂鸣器、MOS 管栅极高速翻转。**

---

## 10.4 Port D

| 引脚 | LQFP100脚号 | 常用功能 | 天空星板载关系 / 建议 |
|---|---:|---|---|
| PD0 | 81 | CAN1_RX、FSMC_D2 | **强烈推荐作为 CAN1_RX** |
| PD1 | 82 | CAN1_TX、FSMC_D3 | **强烈推荐作为 CAN1_TX** |
| PD2 | 83 | UART5_RX、SDIO_CMD、TIM3_ETR | **板载 TF CMD** |
| PD3 | 84 | USART2_CTS、FSMC_CLK | **板载 TF 卡检测 SD_CARD_DET**，用 TF 时不要占 |
| PD4 | 85 | USART2_RTS、FSMC_NOE | 普通 GPIO 也很好用 |
| PD5 | 86 | USART2_TX、FSMC_NWE | **推荐 USART2_TX 的另一组脚** |
| PD6 | 87 | USART2_RX、FSMC_NWAIT | **推荐 USART2_RX 的另一组脚** |
| PD7 | 88 | USART2_CK、FSMC_NE1/NCE2 | 普通 GPIO |
| PD8 | 55 | USART3_TX、FSMC_D13 | **非常推荐做 USART3_TX** |
| PD9 | 56 | USART3_RX、FSMC_D14 | **非常推荐做 USART3_RX** |
| PD10 | 57 | USART3_CK、FSMC_D15 | 普通 GPIO / USART3 时钟 |
| PD11 | 58 | USART3_CTS、FSMC_A16/CLE | 普通 GPIO |
| PD12 | 59 | TIM4_CH1、USART3_RTS、FSMC_A17 | **非常推荐 PWM** |
| PD13 | 60 | TIM4_CH2、FSMC_A18 | **非常推荐 PWM** |
| PD14 | 61 | TIM4_CH3、FSMC_D0 | **非常推荐 PWM** |
| PD15 | 62 | TIM4_CH4、FSMC_D1 | **非常推荐 PWM** |

### 为什么我特别推荐 PD12~PD15？

因为它们是连续的：

```text
PD12 = TIM4_CH1
PD13 = TIM4_CH2
PD14 = TIM4_CH3
PD15 = TIM4_CH4
```

同一个定时器的 4 路通道，用起来非常舒服。

特别适合：

- 4 路 PWM
- 4 路舵机
- 多路占空比输出
- 一组统一频率的电机控制信号

---

## 10.5 Port E

| 引脚 | LQFP100脚号 | 常用功能 | 建议 |
|---|---:|---|---|
| PE0 | 97 | TIM4_ETR、FSMC_NBL0、DCMI_D2 | 普通 GPIO |
| PE1 | 98 | FSMC_NBL1、DCMI_D3 | 普通 GPIO |
| PE2 | 1 | TRACECLK、ETH_MII_TXD3、FSMC_A23 | 普通 GPIO / 以太网 |
| PE3 | 2 | TRACED0、FSMC_A19 | 普通 GPIO |
| PE4 | 3 | TRACED1、FSMC_A20、DCMI_D4 | 普通 GPIO |
| PE5 | 4 | TIM9_CH1、TRACED2、FSMC_A21 | PWM |
| PE6 | 5 | TIM9_CH2、TRACED3、FSMC_A22 | PWM |
| PE7 | 38 | TIM1_ETR、FSMC_D4 | 高级定时器外部触发 |
| PE8 | 39 | TIM1_CH1N、FSMC_D5 | **TIM1 CH1 互补输出** |
| PE9 | 40 | TIM1_CH1、FSMC_D6 | **TIM1_CH1 PWM** |
| PE10 | 41 | TIM1_CH2N、FSMC_D7 | **TIM1 CH2 互补输出** |
| PE11 | 42 | TIM1_CH2、FSMC_D8 | **TIM1_CH2 PWM** |
| PE12 | 43 | TIM1_CH3N、FSMC_D9 | **TIM1 CH3 互补输出** |
| PE13 | 44 | TIM1_CH3、FSMC_D10 | **TIM1_CH3 PWM** |
| PE14 | 45 | TIM1_CH4、FSMC_D11 | **TIM1_CH4 PWM** |
| PE15 | 46 | TIM1_BKIN、FSMC_D12 | TIM1 刹车输入 |

### PE8~PE14 有什么厉害的？

这是 **高级定时器 TIM1** 的一组非常漂亮的引脚。

如果以后做：

- 三相 BLDC
- 半桥/全桥
- 互补 PWM
- 死区控制
- 高级电机控制

TIM1 会比普通定时器更专业。

---

## 10.6 系统、电源和特殊脚

| 丝印/引脚 | 作用 | 注意 |
|---|---|---|
| 5V0 | 5V 电源轨 | **不是 GPIO** |
| 3V3 | 3.3V 电源轨 | 不要误接 5V |
| GND | 数字地 | 通信通常要共地 |
| AGND | 模拟地 | ADC/DAC/参考电压优先考虑 |
| BAT | VBAT / RTC 后备电源路径 | **不是主电源输入** |
| REF | 外部参考电压选择相关 | 不要把它当普通 GPIO |
| NRST | 复位 | 低有效 |
| BOOT0 | 启动模式选择 | 正常运行保持低 |
| SWDIO | 调试数据 | PA13 |
| SWCLK | 调试时钟 | PA14 |
| SWO | 单线跟踪输出 | PB3 |

---

# 11. 按功能反查：我要 UART / CAN / PWM 应该用哪些脚

这一部分比背所有 AF 更实用。

---

## 11.1 UART / USART

### USART1

最直观：

```text
PA9  = USART1_TX
PA10 = USART1_RX
```

天空星已经把它们引到调试接口。

另一组：

```text
PB6 = USART1_TX
PB7 = USART1_RX
```

### USART2

推荐：

```text
PA2 = USART2_TX
PA3 = USART2_RX
```

或：

```text
PD5 = USART2_TX
PD6 = USART2_RX
```

### USART3

非常推荐：

```text
PD8 = USART3_TX
PD9 = USART3_RX
```

也可：

```text
PB10 = USART3_TX
PB11 = USART3_RX
```

以及：

```text
PC10 = USART3_TX
PC11 = USART3_RX
```

但 PC10/PC11 同时属于 TF 卡 SDIO 数据线，使用 TF 时会冲突。

### UART4

```text
PA0 = UART4_TX
PA1 = UART4_RX
```

但 PA0 有 KEY 按键。

另一组：

```text
PC10 = UART4_TX
PC11 = UART4_RX
```

但又和 TF 卡冲突。

### UART5

```text
PC12 = UART5_TX
PD2  = UART5_RX
```

这两个正好都和 TF 卡 SDIO 冲突。

### USART6

```text
PC6 = USART6_TX
PC7 = USART6_RX
```

这组很干净，也很好用。

---

## 11.2 I2C

### I2C1

推荐：

```text
PB6 = SCL
PB7 = SDA
```

或：

```text
PB8 = SCL
PB9 = SDA
```

### I2C2

非常推荐：

```text
PB10 = SCL
PB11 = SDA
```

### I2C3

可用：

```text
PA8 = SCL
PC9 = SDA
```

其中 PC9 同时又是板载 TF 卡的 SDIO_D1，所以如果启用 TF 卡，I2C3 这组并不优雅。

### I2C 的一个重要坑

I2C 的 SDA/SCL 是开漏结构，通常需要外部上拉电阻。

很多传感器模块自带：

```text
4.7k / 10k 上拉
```

如果裸接芯片：

> 不要以为 STM32 内部几十 kΩ 的上拉一定足够让高速 I2C 稳定工作。

---

## 11.3 SPI

### SPI1

最经典：

```text
PA4 = NSS / CS
PA5 = SCK
PA6 = MISO
PA7 = MOSI
```

但这组正是天空星 **SPI Flash** 的板载布线。

青春版 SPI Flash 默认不焊，所以通常还能用，但你仍应先确认：

- 0Ω 连接网络是否焊接
- 是否以后自己补了 Flash
- 是否有其他器件挂在总线上

### SPI2

很推荐：

```text
PB12 = NSS / CS
PB13 = SCK
PB14 = MISO
PB15 = MOSI
```

这组引脚连续、好记。

### SPI3

常用：

```text
PA15 = NSS
PC10 = SCK
PC11 = MISO
PC12 = MOSI
```

但 PC10~PC12 同样被 TF 卡 SDIO 占用。

---

## 11.4 CAN

### CAN1 首推

```text
PD0 = CAN1_RX
PD1 = CAN1_TX
```

这是天空星上非常舒服的一组。

另一组：

```text
PB8 = CAN1_RX
PB9 = CAN1_TX
```

### CAN2

可用：

```text
PB5 = CAN2_RX
PB6 = CAN2_TX
```

或：

```text
PB12 = CAN2_RX
PB13 = CAN2_TX
```

---

## 11.5 ADC

天空星上最常见的外部 ADC 通道：

```text
PA0 -> ADC_IN0
PA1 -> ADC_IN1
PA2 -> ADC_IN2
PA3 -> ADC_IN3
PA4 -> ADC_IN4
PA5 -> ADC_IN5
PA6 -> ADC_IN6
PA7 -> ADC_IN7
PB0 -> ADC_IN8
PB1 -> ADC_IN9
PC0 -> ADC_IN10
PC1 -> ADC_IN11
PC2 -> ADC_IN12
PC3 -> ADC_IN13
PC4 -> ADC_IN14
PC5 -> ADC_IN15
```

### 初学者最推荐的干净 ADC 脚

```text
PC0
PC1
PC4
PC5
```

原因不是它们“更高级”，而是相对不容易碰上 KEY、USB、板载 Flash 等资源。

---

## 11.6 DAC

```text
PA4 = DAC_OUT1
PA5 = DAC_OUT2
```

输出的是模拟电压，不是 PWM。

---

## 11.7 PWM

### 最推荐一组：TIM4

```text
PD12 = TIM4_CH1
PD13 = TIM4_CH2
PD14 = TIM4_CH3
PD15 = TIM4_CH4
```

### 高级 PWM：TIM1

```text
PE9  = TIM1_CH1
PE11 = TIM1_CH2
PE13 = TIM1_CH3
PE14 = TIM1_CH4
```

互补输出：

```text
PE8  = TIM1_CH1N
PE10 = TIM1_CH2N
PE12 = TIM1_CH3N
```

### TIM8 / TIM3 组合

```text
PC6 = TIM8_CH1 / TIM3_CH1
PC7 = TIM8_CH2 / TIM3_CH2
PC8 = TIM8_CH3 / TIM3_CH3
PC9 = TIM8_CH4 / TIM3_CH4
```

但是：

```text
PC8~PC9
```

同时与 TF 卡 SDIO 相关。

---

## 11.8 USB FS

天空星 Type-C：

```text
PA11 = USB_FS_DM
PA12 = USB_FS_DP
```

所以如果要用 USB CDC / HID / DFU / Device：

> PA11、PA12 不要再拿去做别的。

---

## 11.9 TF / SDIO

天空星 TF 卡主要使用：

```text
PC8  = SDIO_D0
PC9  = SDIO_D1
PC10 = SDIO_D2
PC11 = SDIO_D3
PC12 = SDIO_CK
PD2  = SDIO_CMD
PD3  = SD_CARD_DET
```

这是一大片资源。

所以你一旦启用 TF：

> PC8~PC12、PD2、PD3 基本应该整体视为“板载 TF 专用”。

---

# 12. 板载资源占用了哪些引脚

这是选引脚时最重要的“冲突表”。

| 板载资源 | 主要引脚 | 冲突提醒 |
|---|---|---|
| 用户按键 KEY | PA0 | PA0 不再是完全干净的外部输入 |
| 用户 LED | PB2 | PB2 同时是 BOOT1 |
| USB Device | PA11、PA12 | USB 开启时不要复用 |
| TF 卡 | PC8~PC12、PD2 | SDIO |
| TF 检测 | PD3 | 插卡检测 |
| SPI Flash | PA4~PA7 | 青春版芯片不贴，但 PCB 网络存在 |
| USART1 调试口 | PA9、PA10 | 如果接外部串口需注意已有调试连接 |
| SWD | PA13、PA14 | 不建议抢占 |
| SWO | PB3 | 调试跟踪用 |
| LSE | PC14、PC15 | 青春版晶振不贴，但为 LSE 专用位置 |
| HSE | PH0、PH1 | 已接 8 MHz 主晶振 |
| RTC/VBAT | BAT | 不是 GPIO |
| ADC VREF | REF | 不是 GPIO |

---

# 13. ADC、DAC 与三路参考电压怎么理解

## 13.1 ADC 不是“0~3.3V 永远固定”

ADC 实际测量范围由：

```text
VREF+
```

决定。

数据手册给出的基本关系：

```text
0 <= VIN <= VREF+
```

VREF+ 又要求不能高于 VDDA。

如果默认 VREF+ 约为 3.3V：

```text
ADC 0      -> 约 0 V
ADC 4095   -> 约 3.3 V
```

12 位 ADC：

```text
2^12 = 4096
```

近似换算：

```text
Voltage ≈ ADC_Value / 4095 × VREF
```

---

## 13.2 天空星为什么搞“三路参考电压”

原理图特意做了三种 VREF+ 来源选择。

可以理解成：

> ADC 的“尺子”可以换。

大体有：

1. 板内 3.3V / VDDA 路径
2. 板载精密参考电压芯片路径
3. 外部 REF 引脚

【资料】原理图明确写：

> 三路参考电压，三者存其一。

也就是说：

> **不能把多个参考源同时硬接在一起。**

---

## 13.3 青春版精密参考芯片默认不贴

所以不要看到板上有 REF 丝印，就以为：

> “我这个 ADC 已经有独立高精度 3.000V 基准了。”

青春版默认并不是这样。

---

## 13.4 外部 REF 不是随便插个电压就完事

如果以后要外接高精度基准：

- 先看原理图
- 确认当前 0Ω 电阻选择
- 隔离默认参考源
- 再接外部参考

否则可能出现：

> 两个电压源互相顶。

---

## 13.5 ADC 输入不能直接测 5V

即使某些数字 GPIO 是 5V tolerant：

> **ADC 模式不等于 5V 模拟输入安全。**

ADC 输入电压范围仍要求在：

```text
0 ~ VREF+
```

例如 VREF+ ≈ 3.3V：

> 测 5V 必须先分压。

---

## 13.6 ADC 采样不准时先查什么

推荐顺序：

1. VREF / VDDA 是否稳定
2. AGND 是否干净
3. 传感器和板子是否共地
4. 输入是否超过 VREF+
5. ADC Sample Time 是否太短
6. 信号源阻抗是否太高
7. 是否被电机、PWM、DC-DC 噪声污染
8. 是否需要 RC 滤波
9. 是否需要多次采样平均
10. 是否要校准 VREFINT

---

# 14. 定时器、PWM、编码器最容易踩的坑

## 14.1 PSC、ARR 都是“加 1”

典型计数公式：

```text
CounterClock = TimerClock / (PSC + 1)

PWM = CounterClock / (ARR + 1)
```

CCR 控占空比。

例如：

```text
占空比 ≈ CCR / (ARR + 1)
```

---

## 14.2 APB 预分频导致定时器 ×2

再强调一次：

```text
APB1 = 42 MHz
```

不代表 TIM4 一定只跑 42 MHz。

常见 168 MHz 时钟树下：

```text
TIM4 = 84 MHz
```

---

## 14.3 编码器模式要用同一个定时器 CH1 + CH2

例如想用 TIM4 编码器：

```text
PD12 = TIM4_CH1
PD13 = TIM4_CH2
```

这就是一组很好的正交编码器输入。

---

## 14.4 控制电机不要让 STM32 引脚直接扛功率

PWM 脚只输出逻辑信号。

真正驱动：

- 直流电机 -> H 桥驱动
- 步进电机 -> 步进驱动器
- 伺服 -> 伺服驱动器
- MOS 管 -> 合适的栅极驱动 / 电路

---

# 15. CAN 使用注意事项

STM32F407 内部有 **CAN 控制器**，但没有 CANH/CANL 物理层驱动器。

所以：

```text
STM32 CAN_TX / CAN_RX
        ↓
   CAN 收发器
        ↓
     CANH / CANL
```

### 典型收发器

例如 3.3V 逻辑兼容的 CAN 收发器。

不要直接：

```text
PD1 -> CANH
PD0 -> CANL
```

这是错误的。

---

## 15.1 推荐 CAN1 引脚

```text
PD0 = CAN1_RX
PD1 = CAN1_TX
```

这组非常适合你做机器人、电机、底盘通信。

---

## 15.2 CAN 总线常见工程注意

【实践】

- 总线两端通常各放 120Ω 终端电阻
- 不要每个节点都放 120Ω
- CANH/CANL 尽量用双绞线
- 节点支线不要过长
- 非隔离系统最好有参考地
- 波特率和采样点要一致
- MCU 的 CAN RX/TX 只是逻辑层

---

# 16. UART / I2C / SPI 使用技巧

## 16.1 UART

最常见三根线：

```text
MCU_TX -> 对方_RX
MCU_RX <- 对方_TX
GND    -> GND
```

TX 要交叉接 RX。

### 电平

STM32F407 是 3.3V MCU。

USB-TTL 模块要确认逻辑电平兼容 3.3V。

不要拿真正的 ±RS232 电平直接接 STM32。

---

## 16.2 I2C

```text
SCL
SDA
GND
VCC
```

SCL、SDA 一般都需要上拉。

多个模块共用同一总线时：

- 地址不能冲突
- 总上拉不要太强
- 线不要太长
- 速率越高越看重布线质量

---

## 16.3 SPI

典型：

```text
SCK
MOSI
MISO
CS
```

多个 SPI 从机可以共享：

```text
SCK / MOSI / MISO
```

每个设备单独一根 CS。

所以即使天空星未来补焊了 SPI Flash：

> SPI1 也不是绝对不能挂别的设备；关键是 CS 管理正确、总线电气兼容。

---

# 17. DMA 与内存：F407 很重要但很容易忽略的一坑

F407 有：

```text
DMA1
DMA2
```

每个都有多个 Stream。

DMA 可以帮 CPU 搬数据。

例如：

```text
ADC -> RAM
UART -> RAM
RAM -> UART
SPI -> RAM
RAM -> SPI
```

CPU 不需要每个字节亲自搬。

---

## 17.1 CCM RAM 不能给 DMA 当缓冲区

参考手册明确说明：

```text
64 KB CCM 不在 Bus Matrix 中
只能由 CPU 访问
```

所以：

```c
// 概念示例
uint8_t uart_dma_buf[1024];
```

如果链接器把它放进 CCM：

> UART DMA 可能直接不工作。

### 简单记忆

```text
CCM：CPU 的私人高速储物柜
SRAM1/2：CPU 和 DMA 都能进的公共仓库
```

---

## 17.2 什么时候适合把东西放 CCM

【实践】

适合：

- 控制算法中频繁用的数组
- PID / 滤波计算工作区
- 不需要 DMA 的临时数据
- 高频 CPU 运算数据

不适合：

- ADC DMA buffer
- UART DMA buffer
- SPI DMA buffer
- SDIO DMA buffer
- DCMI DMA buffer

---

# 18. TF 卡、SPI Flash、RTC：青春版到底少了什么

## 18.1 TF 卡

TF 卡槽是板载的。

接口为 SDIO 4-bit：

```text
PC8  D0
PC9  D1
PC10 D2
PC11 D3
PC12 CLK
PD2  CMD
PD3  DET
```

原理图里还给 SDIO 数据/命令配置了上拉，CLK 有串联电阻。

### 青春版注意

产品资料注明 TF 的 ESD 保护青春版不贴。

所以在强静电环境：

> 尽量断电插拔，或者至少先释放人体静电。

---

## 18.2 SPI Flash

原理图预留了 SPI Flash：

```text
PA4 CS
PA5 CLK
PA6 MISO
PA7 MOSI
```

但青春版：

> **SPI Flash 芯片默认不贴。**

所以如果网上例程说：

```text
读 W25Q128 ID
```

你运行永远失败，并不一定是 SPI 代码错了。

先看板上到底有没有芯片。

---

## 18.3 低速晶振 LSE

原理图为：

```text
32.768 kHz
```

青春版产品资料写明低速晶振不贴。

因此：

- HSE 8 MHz 可用
- LSE 32.768 kHz 不要默认可用

---

## 18.4 RTC 电池

板上有 RTC 电池位置 / BAT 路径，但电池不贴。

BAT 的作用是：

> 主电源掉电时维持备份域 / RTC。

它不是给整块 F407 供电的。

数据手册中 VBAT 工作范围大约在 1.65 ~ 3.6V 范围。

---

# 19. USB 使用注意事项

板上 USB Device 直接走：

```text
PA11 = DM
PA12 = DP
```

【资料】原理图还加入：

- USB ESD
- 22Ω 串联电阻
- Type-C CC 电阻

所以做：

- USB CDC 虚拟串口
- HID
- MSC
- DFU
- 自定义 USB Device

都很合适。

---

## 19.1 USB 最经典的坑：48 MHz 不对

USB FS 对 48 MHz 时钟要求高。

常见 HSE 8 MHz 配置：

```text
PLLM = 8
PLLN = 336
PLLQ = 7
```

得到：

```text
PLL48 = 48 MHz
```

如果你只顾着 SYSCLK=168 MHz，却把 PLLQ 配错：

> 程序可能正常跑，USB 就是不枚举。

---

## 19.2 USB 线也会坑人

有些 Type-C 线只有供电，没有数据。

现象：

```text
板子亮
PC完全没反应
```

不要第一时间怀疑代码。

换一根确定支持数据传输的线。

---

# 20. GPIO 电压、电流和 5V 容忍问题

## 20.1 STM32F407 本质上是 3.3V MCU

正常 GPIO 输出高电平接近：

```text
3.3V
```

不是 5V。

---

## 20.2 “5V tolerant”不是“所有脚随便接 5V”

数据手册中很多数字 I/O 标为：

```text
FT = Five-volt tolerant
```

但并不是所有引脚、所有工作模式都等价。

### 初学者最安全原则

如果不知道这个脚是不是 FT：

> **按 3.3V 上限处理。**

尤其：

- ADC 模拟输入
- DAC
- 电源脚
- VREF
- 晶振脚

不要拿“F407 有很多 5V 容忍 IO”当万能护身符。

---

## 20.3 25mA 不是“推荐每个脚输出 25mA”

数据手册的 25mA 等数字属于绝对最大额定条件中的限制之一。

“绝对最大”含义是：

> 超过容易永久损坏，不代表应该长期贴着这个值工作。

【实践】GPIO 更适合作为：

- 逻辑控制
- 小电流 LED
- 驱动三极管 / MOSFET 输入
- 外设数字信号

不要把 GPIO 当电源。

---

# 21. 推荐的“不会互相打架”的常用引脚组合

如果你只是想赶紧做项目，不想每天查 AF 表，可以优先按下面的习惯选。

| 用途 | 推荐引脚 | 原因 |
|---|---|---|
| SWD 下载 | PA13 / PA14 | 固定保留 |
| 调试串口 | PA9 / PA10 | 板载调试口已引出 |
| USART2 | PA2 / PA3 | 简单、连续、好记 |
| USART3 | PD8 / PD9 | 很干净 |
| USART6 | PC6 / PC7 | 很干净 |
| I2C1 | PB6 / PB7 | 最常见 |
| I2C2 | PB10 / PB11 | 很整齐 |
| SPI2 | PB12~PB15 | 一整组连续 |
| CAN1 | PD0 / PD1 | **强烈推荐** |
| CAN2 | PB5 / PB6 | 方便 |
| 4 路 PWM | PD12~PD15 | TIM4 四通道连续 |
| 高级 PWM | PE9/11/13/14 | TIM1 |
| 编码器 | PD12/PD13 | TIM4 CH1+CH2 |
| ADC | PC0~PC5 | 相对少板载冲突 |
| DAC | PA4 / PA5 | 固定 DAC |
| USB | PA11 / PA12 | 板载 Type-C |
| TF | PC8~PC12 + PD2 | 板载 SDIO |

---

## 21.1 一个非常实用的机器人项目分配例子

假设你要同时做：

- ST-Link 调试
- 1 路串口连接树莓派
- 1 路 CAN
- 4 路 PWM
- I2C IMU
- ADC
- USB 暂时不用
- TF 暂时不用

可以考虑：

```text
SWD:
PA13 SWDIO
PA14 SWCLK

树莓派串口:
PD8  USART3_TX
PD9  USART3_RX

CAN1:
PD0  CAN1_RX
PD1  CAN1_TX

4路PWM:
PD12 TIM4_CH1
PD13 TIM4_CH2
PD14 TIM4_CH3
PD15 TIM4_CH4

I2C:
PB6 I2C1_SCL
PB7 I2C1_SDA

ADC:
PC0 ADC_IN10
PC1 ADC_IN11
```

这样资源很清楚，板载 USB、TF、KEY、LED 基本都不互相撞。

---

# 22. 常见故障排查表

## 22.1 Keil 能编译但下载不了

先查：

1. 选没选对 STM32F407VE
2. STM32F4 Device Pack 是否正确安装
3. ST-Link 驱动是否正常
4. SWDIO / SWCLK 是否接反
5. GND 是否共地
6. 板子有没有供电
7. PA13 / PA14 是否被程序改掉
8. SWD 频率是否太高
9. 尝试 Connect Under Reset
10. NRST 是否接到 ST-Link

---

## 22.2 下载成功但程序不运行

先查：

1. BOOT0 是否保持高
2. 是否进了 System Memory
3. 时钟初始化是否卡死
4. HSE 设置是否正确为外部晶振
5. 是否误以为有 LSE
6. Flash 起始地址 / 大小是否配错
7. 是否选了错误芯片容量

---

## 22.3 用户 LED 不亮

确认：

```text
PB2
```

并且按本板电路：

```text
输出高 -> 亮
输出低 -> 灭
```

还要注意 PB2 是 BOOT1，有板载下拉。

---

## 22.4 KEY 一直是 0 / 1

KEY 是：

```text
PA0
```

板载有下拉，按下接 3.3V。

所以预期：

```text
松开 = 0
按下 = 1
```

---

## 22.5 UART 全是乱码

检查：

- 波特率
- 系统时钟
- APB 时钟
- TX/RX 是否交叉
- 共地
- 数据位
- 停止位
- 校验位
- 对方是不是 5V TTL
- 对方是不是 RS232 电平

---

## 22.6 CAN 完全没波形

最先问一句：

> **有没有 CAN 收发器？**

STM32 内部只有 CAN 控制器。

然后查：

- AF 配置
- CAN 时钟
- 波特率
- 终端 120Ω
- CANH/CANL 是否接反
- 两端是否共参考地
- 收发器 STB/EN 是否正确

---

## 22.7 ADC 数值乱跳

检查：

- 输入有没有悬空
- VREF 是否稳定
- AGND
- 输入阻抗
- Sample Time
- 电机噪声
- 是否超过 3.3V/VREF
- DMA buffer 是否误放 CCM
- 是否需要 RC + 软件平均

---

## 22.8 USB 不识别

检查：

- 数据线是否真有数据
- PA11/PA12 有没有被占
- PLL48 是否 48 MHz
- USB Device 中间件配置
- 时钟源
- BOOT0/DFU 进入顺序
- PC 驱动

---

## 22.9 TF 卡初始化失败

检查：

- PC8~PC12、PD2 是否被别的外设占
- SDIO 时钟
- FATFS 配置
- 卡是否格式化
- SDIO 1bit/4bit 模式
- 上拉
- 青春版 TF ESD 未贴并不是“TF不能用”，但插拔防护较弱

---

# 23. 建议你的学习顺序

不要第一天就把 CAN + SDIO + DMA + FreeRTOS + USB 一次性全开。

推荐：

## 第 1 阶段：确认板活着

### 实验 1：PB2 LED

目标：

```text
PB2 1秒亮
PB2 1秒灭
```

理解：

- GPIO 输出
- RCC 时钟
- HAL_Delay / SysTick

---

### 实验 2：PA0 KEY

目标：

```text
按 KEY -> LED亮
松开 -> LED灭
```

理解：

- GPIO 输入
- 上拉/下拉
- 按键消抖

---

## 第 2 阶段：串口

用：

```text
PA9 / PA10
```

或：

```text
PD8 / PD9
```

实现：

```text
printf("hello F407\r\n");
```

理解：

- UART
- 波特率
- 中断
- 接收缓冲区

---

## 第 3 阶段：定时器 PWM

用：

```text
PD12 = TIM4_CH1
```

先输出固定 PWM。

再学习：

- PSC
- ARR
- CCR
- TimerClock ×2 坑

---

## 第 4 阶段：ADC

用：

```text
PC0
```

接 0~3.3V 电位器。

学习：

- VREF
- ADC 通道
- Sample Time
- DMA

---

## 第 5 阶段：I2C

接一个 IMU。

推荐：

```text
PB6 SCL
PB7 SDA
```

学习：

- 地址
- ACK/NACK
- 上拉
- 寄存器读写

---

## 第 6 阶段：CAN

推荐：

```text
PD0 CAN1_RX
PD1 CAN1_TX
```

外接 CAN 收发器。

学习：

- 波特率
- Filter
- FIFO
- 标准帧/扩展帧
- 终端匹配

---

## 第 7 阶段：DMA

先：

```text
ADC + DMA
```

再：

```text
UART + DMA
```

并正式理解：

> 为什么 DMA buffer 不能放 CCM。

---

## 第 8 阶段：TF / USB / FreeRTOS

最后再上：

- SDIO + FATFS
- USB CDC
- FreeRTOS
- 多任务
- 大型机器人项目

这样会比“一次打开所有外设然后满屏红错”快很多。

---

# 24. 资料页码索引

以下方便你以后回原始资料核对。

## 《立创梁山派·天空星开发板原理图_2024-01-17.pdf》

- p1：层次总框图、板载资源与接口连接
- p2：RST / KEY / BOOT0 / PB2 LED
- p3：USB、5V、3.3V、保护、电源、RTC 电池、参考电压
- p4：TF 卡与 SPI Flash
- p5：STM32F407 LQFP100 最小系统、8MHz HSE、32.768kHz LSE
- p6：VDDA/VREF/VCAP、三路参考电压、数字地/模拟地
- p7：双路 80PIN 排针
- p8：SWD/SWO/USART1 调试接口
- p9：安装孔接地

## 《天空星-STM32-引脚分配图.pdf》

- p1：左侧排针 + 常用复用功能
- p2：右侧排针 + 常用复用功能
- p3：开发板正反面实物位置

## 《STM32F407数据手册.pdf》

重点章节：

- Features：芯片总体资源
- Ordering information：`VET6` 型号含义
- Pinouts and pin description：LQFP100 管脚
- Table 9 Alternate function mapping：**所有 AF 复用功能**
- Electrical characteristics：电压、电流、ADC、USB、SPI 等电气限制

## 《STM32F4xx参考手册.pdf》

重点章节：

- Memory and bus architecture
- Boot configuration
- RCC 时钟树
- GPIO
- DMA
- ADC
- Timer
- USART
- SPI/I2C
- bxCAN
- SDIO
- USB

---

# 最后给初学者的 12 条“保命口诀”

1. **VET6 = 512 KB Flash，不是 1 MB。**
2. **板载 Type-C 是 USB Device，不是 ST-Link。**
3. **SWDIO=PA13，SWCLK=PA14，初学阶段别抢。**
4. **HSE 是 8 MHz。**
5. **青春版 LSE 32.768 kHz 默认不贴。**
6. **青春版 SPI Flash 默认不贴。**
7. **PB2 是用户 LED，同时是 BOOT1。**
8. **PA0 是 KEY，同时也是 ADC/TIM/UART 等复用脚。**
9. **使用 TF 卡后 PC8~PC12、PD2、PD3 基本别再分给别的外设。**
10. **CAN_TX/RX 不能直接接 CANH/CANL，必须经过收发器。**
11. **ADC 输入范围是 0~VREF+，不能因为“GPIO 5V tolerant”就把 5V 往 ADC 灌。**
12. **DMA 不认识 CCM RAM；DMA 缓冲区放 SRAM1/SRAM2。**

---

> 版本说明：本手册以你本次提供的资料为准，针对「天空星 STM32F407VET6 青春版」整理。  
> 如果后续你的实物板版本、BOM 或焊接情况不同，应以你手里板子的实际器件 + 对应版本原理图为最终依据。
