"""Upload frame images and send MMS through the higher-balance provider."""
import ast


def send_picture(fileName, number, title, *, logger,
                 imgbb_api_key, twilio_account_sid, twilio_auth_token,
                 twilio_msg_svc_id, clicksend_username, clicksend_password,
                 imgbb_sdk=None, twilio_factory=None, clicksend_sdk=None):
    """Send an image and return the provider label used by the GUI."""
    if imgbb_sdk is None:
        import imgbbpy as imgbb_sdk
    if twilio_factory is None:
        from twilio.rest import Client as twilio_factory
    if clicksend_sdk is None:
        import clicksend_client as clicksend_sdk
    imgbb = imgbb_sdk.SyncClient(imgbb_api_key)
    imgBBImage = imgbb.upload(file=fileName, expiration=60) # seconds
    logger.info("sendText: imgbb={}".format(imgBBImage.url))

    link=imgBBImage.url
    logger.info("sendText: link={}".format(link))

    twilioClient = twilio_factory(twilio_account_sid, twilio_auth_token)
    twilioBalance = float(twilioClient.balance.fetch().balance)
    logger.info("sendText: twiliobalance={}".format(twilioBalance))

    clickSendConfig = clicksend_sdk.Configuration()
    clickSendConfig.username = clicksend_username
    clickSendConfig.password = clicksend_password
    clickSendAccountAPI = clicksend_sdk.AccountApi(clicksend_sdk.ApiClient(clickSendConfig))
    clickSendResponse = ast.literal_eval(clickSendAccountAPI.account_get())
    clickSendBalance = float(clickSendResponse["data"]["balance"])
    logger.info("sendText: clickSendbalance={}".format(clickSendBalance))

    if twilioBalance > clickSendBalance:
        logger.info("sendText: useTwilio")
        message=twilioClient.messages.create(
            messaging_service_sid=twilio_msg_svc_id,
            to="+{}".format(number),
            body=title,
            media_url=link,
        )
        logger.info("sendText: twilio error={}:{}".format(message.error_code,message.error_message))
        logger.info("sendText: twilio price={}".format(message.price))
        logger.info("sendText: twilio status={}".format(message.status))
        provider='(T)'

    else:
        logger.info("sendText: useClickSend")
        clickSendMMSApi = clicksend_sdk.MMSApi(clicksend_sdk.ApiClient(clickSendConfig))
        clickSendMessage=clicksend_sdk.MmsMessage(to="+{}".format(number),
                                    body=title,
                                    subject=title,
                                    country='US')
        clickSendMessages = clicksend_sdk.MmsMessageCollection(
            media_file=link,
            messages=[clickSendMessage])
        # Send MMS clicksend
        response = ast.literal_eval(clickSendMMSApi.mms_send_post(clickSendMessages))
        logger.info("sendText: click_send cost={}".format(response["data"]["total_price"]))
        logger.info("sendText: click_send code={}".format(response["response_code"]))
        logger.info("sendText: click_send msg={}".format(response["response_msg"]))
        provider='(CS)'

    return provider
