import unittest
from unittest.mock import Mock
from pictureframe.picture_messaging import send_picture

class MessagingTests(unittest.TestCase):
    def setUp(self):
        self.img = Mock()
        self.img.SyncClient.return_value.upload.return_value.url = 'https://example.test/image'
        self.tw = Mock()
        self.cs = Mock()
        self.cs.MMSApi.return_value.mms_send_post.return_value = repr(dict(data=dict(total_price=1), response_code='OK', response_msg='sent'))

    def send(self, tw=2, cs=1):
        self.tw.return_value.balance.fetch.return_value.balance = str(tw)
        self.cs.AccountApi.return_value.account_get.return_value = repr(dict(data=dict(balance=cs)))
        return send_picture('cur.jpg', '123', 'title', logger=Mock(), **dict(zip(('imgbb_api_key', 'twilio_account_sid', 'twilio_auth_token', 'twilio_msg_svc_id', 'clicksend_username', 'clicksend_password'), ('key', 'sid', 'token', 'svc', 'user', 'pass'), strict=True)), imgbb_sdk=self.img, twilio_factory=self.tw, clicksend_sdk=self.cs)

    def test_twilio(self):
        self.assertEqual(self.send(), '(T)')
        self.tw.return_value.messages.create.assert_called_once_with(messaging_service_sid='svc', to='+123', body='title', media_url='https://example.test/image')
        self.cs.MMSApi.assert_not_called()

    def test_clicksend(self):
        self.assertEqual(self.send(1, 2), '(CS)')
        self.cs.MmsMessage.assert_called_once_with(to='+123', body='title', subject='title', country='US')
        self.cs.MmsMessageCollection.assert_called_once_with(media_file='https://example.test/image', messages=[self.cs.MmsMessage.return_value])
        self.cs.MMSApi.return_value.mms_send_post.assert_called_once_with(self.cs.MmsMessageCollection.return_value)
        self.tw.return_value.messages.create.assert_not_called()

    def test_tie(self):
        self.assertEqual(self.send(2, 2), '(CS)')

    def test_upload_expiration(self):
        self.send()
        self.img.SyncClient.return_value.upload.assert_called_once_with(file='cur.jpg', expiration=60)

    def test_upload_failure(self):
        self.img.SyncClient.return_value.upload.side_effect = RuntimeError('upload failed')
        with self.assertRaisesRegex(RuntimeError, 'upload failed'):
            self.send()
        self.tw.assert_not_called()
        self.cs.AccountApi.assert_not_called()
