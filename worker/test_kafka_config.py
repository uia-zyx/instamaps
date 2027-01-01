import tempfile
from pathlib import Path
import unittest
from kafka_config import kafka_config

class KafkaTransportTests(unittest.TestCase):
    def test_local_default(self):
        self.assertEqual(kafka_config({'KAFKA_BOOTSTRAP_SERVERS':'kafka:9092'}),
                         {'bootstrap.servers':'kafka:9092','security.protocol':'plaintext'})
    def test_tls_verifies_hostname_and_cert(self):
        config=kafka_config({'KAFKA_BOOTSTRAP_SERVERS':'kafka.example:9093','KAFKA_SECURITY_PROTOCOL':'SSL'})
        self.assertIs(config['enable.ssl.certificate.verification'],True)
        self.assertEqual(config['ssl.endpoint.identification.algorithm'],'https')
    def test_scram_tls_secret(self):
        with tempfile.TemporaryDirectory() as folder:
            ca=Path(folder)/'ca.crt';ca.write_text('fixture only')
            config=kafka_config({'KAFKA_BOOTSTRAP_SERVERS':'kafka.example:9094','KAFKA_SECURITY_PROTOCOL':'SASL_SSL',
              'KAFKA_SASL_MECHANISM':'SCRAM-SHA-256','KAFKA_SASL_USERNAME':'service','KAFKA_SASL_PASSWORD':'fixture secret',
              'KAFKA_SSL_CA_LOCATION':str(ca)})
            self.assertEqual(config['ssl.ca.location'],str(ca))
            self.assertEqual(config['sasl.mechanism'],'SCRAM-SHA-256')
            self.assertEqual(config['sasl.username'],'service')
    def test_no_insecure_sasl_plaintext(self):
        with self.assertRaises(ValueError):
            kafka_config({'KAFKA_BOOTSTRAP_SERVERS':'remote','KAFKA_SECURITY_PROTOCOL':'SASL_PLAINTEXT'})
        with self.assertRaises(ValueError):
            kafka_config({'KAFKA_BOOTSTRAP_SERVERS':'remote','KAFKA_SASL_PASSWORD':'secret'})
    def test_missing_secret_ca_or_servers(self):
        for env in ({},{'KAFKA_BOOTSTRAP_SERVERS':'remote','KAFKA_SECURITY_PROTOCOL':'SASL_SSL'},
                    {'KAFKA_BOOTSTRAP_SERVERS':'remote','KAFKA_SECURITY_PROTOCOL':'SSL','KAFKA_SSL_CA_LOCATION':'relative-ca.crt'}):
            with self.subTest(env=env),self.assertRaises(ValueError):kafka_config(env)

if __name__=='__main__': unittest.main()
