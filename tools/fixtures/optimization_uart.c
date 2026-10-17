int main(void){
 unsigned result;
 huart3.Instance=USART3;
 complete_inside=1;
 result=begin_transaction(TXN_MOTION,3,0,0,12345);
 CHECK(result);CHECK(masked==1);CHECK(published);CHECK(g_uart_tx_busy==0);
 CHECK(g_transaction==TXN_MOTION);CHECK(__get_PRIMASK()==0);
 g_transaction=TXN_NONE;complete_inside=0;
 CHECK(begin_transaction(TXN_MOTION,3,0,0,12345));CHECK(g_uart_tx_busy==1);
 HAL_UART_TxCpltCallback(&huart3);CHECK(g_uart_tx_busy==0);
 g_transaction=TXN_NONE;fail_submit=1;
 CHECK(!begin_transaction(TXN_MOTION,3,0,0,12345));CHECK(g_uart_tx_busy==0&&g_transaction==TXN_NONE);
 CHECK(__get_PRIMASK()==0);__disable_irq();
 CHECK(!begin_transaction(TXN_MOTION,3,0,0,12345));CHECK(__get_PRIMASK()==1);__enable_irq();
 CHECK(submit_calls==4);
 fail_submit=0;__disable_irq();CHECK(begin_transaction(TXN_MOTION,3,0,0,12345));CHECK(__get_PRIMASK()==1);__enable_irq();
 CHECK(g_uart_tx_busy==1);CHECK(!begin_transaction(TXN_MOTION,3,0,0,12345));CHECK(submit_calls==5);
 HAL_UART_TxCpltCallback(&huart3);CHECK(!g_uart_tx_busy);
 return 0;
}
