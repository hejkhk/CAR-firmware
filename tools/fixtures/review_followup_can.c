static void recovery_reset(void) {
 memset(&instance,0,sizeof(instance));memset(&handle,0,sizeof(handle));
 handle.Instance=&instance;handle.State=HAL_CAN_STATE_LISTENING;
 submitted=0;immediate=fail_submit=no_mailbox=0;free_mailboxes=3;abort_fail=0;follow_ms=100;
 test_us=1000000;clock_step=0;abort_calls=restart_calls=0;error_flags=0;
 (void)MotorCAN_Init(&handle);restart_calls=0;
}
static void inject_busoff(void) {
 error_flags=HAL_CAN_ERROR_BOF;instance.ESR=CAN_ESR_BOFF;
 HAL_CAN_ErrorCallback(&handle);instance.ESR=0; /* ABOM recovered, no TX callback */
}
static unsigned recovery_empty(void) {
 recovery_reset();g_tx_frame_in_flight=g_tx_finishes_command=1;inject_busoff();
 MotorCAN_Process();CHECK(!g_recovery_requested&&!g_tx_frame_in_flight);
 CHECK(g_diag.safety_stop_count==1&&g_tx_count==4&&submitted==0);
 CHECK(g_command_gap_valid);test_us+=1999;MotorCAN_Process();CHECK(submitted==0);
 test_us++;MotorCAN_Process();CHECK(submitted==1&&last_fn==0xfa&&last_param==1);
 return 0;
}
static unsigned recovery_pending(void) {
 uint8_t speed[11]={0xc5,1,0xf1,0,100,0x41,0x20,0,0,0x7c,0x5c};unsigned i;
 recovery_reset();CHECK(!MotorCAN_QueueRawCommand(speed,11));MotorCAN_TryTransmit();
 CHECK(submitted==1&&g_tx_frame_in_flight&&g_tx_count==1&&g_tx_queue[g_tx_tail].offset==8);
 free_mailboxes=2;inject_busoff();MotorCAN_Process();
 CHECK(g_recovery_requested&&g_tx_frame_in_flight&&abort_calls==1&&submitted==1);
 MotorCAN_Process();CHECK(abort_calls==1&&submitted==1); /* no busy-wait / resubmit */
 free_mailboxes=3;MotorCAN_Process();
 CHECK(!g_recovery_requested&&!g_tx_frame_in_flight&&g_tx_count==4&&submitted==1);
 /* Old partial speed command is discarded; only fresh disable commands follow. */
 for(i=0;i<4;i++){
  test_us+=2000;MotorCAN_Process();CHECK(last_fn==0xfa&&last_param==1);
  HAL_CAN_TxMailbox0CompleteCallback(&handle);
 }
 CHECK(submitted==5&&!g_tx_count&&!g_tx_frame_in_flight);
 return 0;
}
static unsigned recovery_manual(void) {
 recovery_reset();g_tx_frame_in_flight=1;free_mailboxes=2;
 error_flags=HAL_CAN_ERROR_BOF;instance.ESR=CAN_ESR_BOFF;HAL_CAN_ErrorCallback(&handle);
 g_recovery_started_ms=0;MotorCAN_TryRecovery();
 CHECK(restart_calls==1&&g_tx_frame_in_flight&&g_recovery_requested);
 instance.ESR=0;MotorCAN_TryRecovery();CHECK(abort_calls==1&&g_recovery_requested);
 free_mailboxes=3;MotorCAN_Process();CHECK(!g_recovery_requested&&!g_tx_frame_in_flight);
 return 0;
}
static unsigned abort_failure_backoff(void) {
 unsigned i;recovery_reset();g_tx_frame_in_flight=1;free_mailboxes=2;abort_fail=1;inject_busoff();
 for(i=100;i<600;i++){follow_ms=i;MotorCAN_Process();}
 CHECK(abort_calls==5&&g_recovery_requested&&g_tx_frame_in_flight&&submitted==0);
 CHECK(g_diag.tx_hal_errors==5);
 abort_fail=0;follow_ms=600;MotorCAN_Process();CHECK(abort_calls==6&&g_recovery_requested);
 free_mailboxes=3;MotorCAN_Process();CHECK(!g_recovery_requested&&!g_tx_frame_in_flight);
 return 0;
}
static unsigned abort_retry_wrap(void) {
 recovery_reset();g_tx_frame_in_flight=1;free_mailboxes=2;abort_fail=1;follow_ms=0xffffffd0u;inject_busoff();
 MotorCAN_Process();CHECK(abort_calls==1);
 follow_ms+=99u;MotorCAN_Process();CHECK(abort_calls==1);
 follow_ms++;MotorCAN_Process();CHECK(abort_calls==2&&g_tx_frame_in_flight&&g_recovery_requested);
 return 0;
}
static const uint8_t unlock_ids[4]={1,2,3,4};
static void drain_unlock(void) {
 unsigned i;for(i=0;i<20;i++){
  test_us+=2000;MotorCAN_Process();if(g_tx_frame_in_flight)HAL_CAN_TxMailbox0CompleteCallback(&handle);
 }
}
static unsigned unlock_boff(void) {
 MotorCAN_Diagnostics_t d;recovery_reset();CHECK(follow_ready());instance.ESR=CAN_ESR_BOFF;
 MotorCAN_GetDiagnostics(&d);CHECK(d.listening);CHECK(!follow_ready());return 0;
}
static unsigned unlock_recovering(void) {
 recovery_reset();inject_busoff();CHECK(!follow_ready());return 0;
}
static unsigned unlock_all_tx_completed(void) {
 unsigned i;recovery_reset();inject_busoff();MotorCAN_Process();CHECK(!follow_ready());
 for(i=0;i<3;i++){test_us+=2000;MotorCAN_Process();HAL_CAN_TxMailbox0CompleteCallback(&handle);CHECK(!follow_ready());}
 test_us+=2000;MotorCAN_Process();CHECK(!g_tx_count&&g_tx_frame_in_flight&&!follow_ready());
 HAL_CAN_TxMailbox0CompleteCallback(&handle);CHECK(follow_ready());return 0;
}
static unsigned unlock_submit_failure(void) {
 recovery_reset();CHECK(!MotorCAN_DisableNow(unlock_ids,4,true));fail_submit=1;MotorCAN_Process();
 CHECK(!follow_ready());fail_submit=0;drain_unlock();CHECK(follow_ready());return 0;
}
static unsigned unlock_abort_requeues(void) {
 recovery_reset();CHECK(!MotorCAN_DisableNow(unlock_ids,4,true));MotorCAN_Process();
 HAL_CAN_TxMailbox0AbortCallback(&handle);CHECK(!follow_ready());drain_unlock();CHECK(follow_ready());return 0;
}
static unsigned unlock_replacement(void) {
 unsigned i;recovery_reset();CHECK(!MotorCAN_DisableNow(unlock_ids,4,true));MotorCAN_Process();
 CHECK(!MotorCAN_DisableNow(unlock_ids,4,true));HAL_CAN_TxMailbox0CompleteCallback(&handle);
 for(i=0;i<3;i++){test_us+=2000;MotorCAN_Process();HAL_CAN_TxMailbox0CompleteCallback(&handle);CHECK(!follow_ready());}
 drain_unlock();CHECK(follow_ready());return 0;
}
static unsigned unlock_second_fault(void) {
 recovery_reset();CHECK(!MotorCAN_DisableNow(unlock_ids,4,true));MotorCAN_Process();
 inject_busoff();HAL_CAN_TxMailbox0CompleteCallback(&handle);CHECK(!follow_ready());drain_unlock();CHECK(follow_ready());return 0;
}
static unsigned unlock_readonly_and_hal_state(void) {
 uint8_t p[5]={0xc5,1,0x20,0xe6,0x5c};recovery_reset();CHECK(!MotorCAN_DisableNow(unlock_ids,4,true));drain_unlock();
 CHECK(follow_ready());CHECK(!MotorCAN_QueueRawCommand(p,5));test_us+=2000;MotorCAN_Process();
 CHECK(g_tx_frame_in_flight&&follow_ready());handle.State=HAL_CAN_STATE_READY;CHECK(!follow_ready());return 0;
}
volatile unsigned follow_cases[13];
int main(void) {
 (void)masked;(void)published;
 follow_cases[0]=recovery_empty();follow_cases[1]=recovery_pending();follow_cases[2]=recovery_manual();
 follow_cases[3]=abort_failure_backoff();follow_cases[4]=abort_retry_wrap();
 follow_cases[5]=unlock_boff();follow_cases[6]=unlock_recovering();follow_cases[7]=unlock_all_tx_completed();
 follow_cases[8]=unlock_submit_failure();follow_cases[9]=unlock_abort_requeues();follow_cases[10]=unlock_replacement();
 follow_cases[11]=unlock_second_fault();follow_cases[12]=unlock_readonly_and_hal_state();
 {unsigned i,failed=0;for(i=0;i<13;i++)failed+=!!follow_cases[i];return failed;}
}
