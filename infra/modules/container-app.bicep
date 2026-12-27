// One container app on the Consumption profile: small, scales to zero, one replica.
param name string
param location string
param environmentId string
param image string
param port int

@description('true: reachable from the internet. false: only from the same environment')
param external bool

param env array = []

@description('In quarters of a vCPU; each comes with 0.5 GiB of memory')
@allowed([1, 2])
param size int = 1

@description('Secret name to value')
@secure()
param secrets object = {}

param registryUsername string = ''
@secure()
param registryPassword string = ''

@description('Empty: Container Apps checks the TCP port instead')
param livenessPath string = ''
param readinessPath string = ''

var privateRegistry = !empty(registryPassword)
var registrySecret = 'registry-password'

var tcp = { tcpSocket: { port: port } }

resource app 'Microsoft.App/containerApps@2025-01-01' = {
  name: name
  location: location
  properties: {
    environmentId: environmentId
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      maxInactiveRevisions: 5
      ingress: {
        external: external
        targetPort: port
        transport: 'auto'
        // Plain HTTP is redirected to HTTPS.
        allowInsecure: false
      }
      registries: privateRegistry
        ? [{ server: 'ghcr.io', username: registryUsername, passwordSecretRef: registrySecret }]
        : []
      secrets: concat(
        map(items(secrets), item => { name: item.key, value: item.value }),
        privateRegistry ? [{ name: registrySecret, value: registryPassword }] : []
      )
    }
    template: {
      containers: [
        {
          name: 'app'
          image: image
          env: env
          resources: size == 1
            ? { cpu: json('0.25'), memory: '0.5Gi' }
            : { cpu: json('0.5'), memory: '1Gi' }
          probes: [
            union(
              { type: 'Startup', periodSeconds: 3, timeoutSeconds: 3, failureThreshold: 40 },
              empty(livenessPath) ? tcp : { httpGet: { path: livenessPath, port: port } }
            )
            union(
              { type: 'Liveness', periodSeconds: 30, timeoutSeconds: 5, failureThreshold: 3 },
              empty(livenessPath) ? tcp : { httpGet: { path: livenessPath, port: port } }
            )
            union(
              { type: 'Readiness', periodSeconds: 10, timeoutSeconds: 12, failureThreshold: 3 },
              empty(readinessPath) ? tcp : { httpGet: { path: readinessPath, port: port } }
            )
          ]
        }
      ]
      // One replica caps both the cost and the load on the free database.
      scale: {
        minReplicas: 0
        maxReplicas: 1
        rules: [{ name: 'http', http: { metadata: { concurrentRequests: '50' } } }]
      }
    }
  }
}

output fqdn string = app.properties.configuration.ingress.fqdn
