/* USER CODE BEGIN Header */
/**
  ******************************************************************************
  * @file           : main.h
  * @brief          : Header for main.c file.
  *                   This file contains the common defines of the application.
  ******************************************************************************
  * @attention
  *
  * Copyright (c) 2026 STMicroelectronics.
  * All rights reserved.
  *
  * This software is licensed under terms that can be found in the LICENSE file
  * in the root directory of this software component.
  * If no LICENSE file comes with this software, it is provided AS-IS.
  *
  ******************************************************************************
  */
/* USER CODE END Header */

/* Define to prevent recursive inclusion -------------------------------------*/
#ifndef __MAIN_H
#define __MAIN_H

#ifdef __cplusplus
extern "C" {
#endif

/* Includes ------------------------------------------------------------------*/
#include "stm32f1xx_hal.h"

/* Private includes ----------------------------------------------------------*/
/* USER CODE BEGIN Includes */

/* USER CODE END Includes */

/* Exported types ------------------------------------------------------------*/
/* USER CODE BEGIN ET */

/* USER CODE END ET */

/* Exported constants --------------------------------------------------------*/
/* USER CODE BEGIN EC */

/* USER CODE END EC */

/* Exported macro ------------------------------------------------------------*/
/* USER CODE BEGIN EM */

/* USER CODE END EM */

/* Exported functions prototypes ---------------------------------------------*/
void Error_Handler(void);

/* USER CODE BEGIN EFP */

/* USER CODE END EFP */

/* Private defines -----------------------------------------------------------*/
#define FLASH_CS_Pin GPIO_PIN_4
#define FLASH_CS_GPIO_Port GPIOA
#define HOME_J1_Pin GPIO_PIN_0
#define HOME_J1_GPIO_Port GPIOB
#define HOME_J1_EXTI_IRQn EXTI0_IRQn
#define HOME_J2_Pin GPIO_PIN_1
#define HOME_J2_GPIO_Port GPIOB
#define HOME_J2_EXTI_IRQn EXTI1_IRQn
#define HOME_J3_Pin GPIO_PIN_10
#define HOME_J3_GPIO_Port GPIOB
#define HOME_J3_EXTI_IRQn EXTI15_10_IRQn
#define HOME_J4_Pin GPIO_PIN_11
#define HOME_J4_GPIO_Port GPIOB
#define HOME_J4_EXTI_IRQn EXTI15_10_IRQn
#define HOME_J5_Pin GPIO_PIN_12
#define HOME_J5_GPIO_Port GPIOB
#define HOME_J5_EXTI_IRQn EXTI15_10_IRQn
#define HOME_J6_Pin GPIO_PIN_13
#define HOME_J6_GPIO_Port GPIOB
#define HOME_J6_EXTI_IRQn EXTI15_10_IRQn
#define ESTOP_IN_Pin GPIO_PIN_14
#define ESTOP_IN_GPIO_Port GPIOB
#define ESTOP_IN_EXTI_IRQn EXTI15_10_IRQn

/* USER CODE BEGIN Private defines */

/* USER CODE END Private defines */

#ifdef __cplusplus
}
#endif

#endif /* __MAIN_H */
