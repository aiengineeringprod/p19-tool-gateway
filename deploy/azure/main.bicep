// P19 tool gateway on Azure Container Apps. Template only: it was not deployed or validated
// with `az bicep build` in this environment. Secrets are referenced from Key Vault, never inlined.
@description('Short name used for resource names')
param prefix string = 'p19gw'
param location string = resourceGroup().location
@description('Container image for the API, pushed to the registry below')
param apiImage string
@description('Container image for the UI')
param uiImage string
@secure()
@description('Administrator password for PostgreSQL Flexible Server (store in Key Vault)')
param dbAdminPassword string

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: '${prefix}-id'
  location: location
}

resource pg 'Microsoft.DBforPostgreSQL/flexibleServers@2023-12-01-preview' = {
  name: '${prefix}-pg'
  location: location
  sku: { name: 'Standard_B1ms', tier: 'Burstable' }
  properties: {
    version: '16'
    administratorLogin: 'p19admin'
    administratorLoginPassword: dbAdminPassword
    storage: { storageSizeGB: 32 }
    backup: { backupRetentionDays: 7, geoRedundantBackup: 'Disabled' }
    authConfig: { activeDirectoryAuth: 'Enabled', passwordAuth: 'Enabled' }
  }
}

resource env 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: '${prefix}-env'
  location: location
  properties: {}
}

resource api 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${prefix}-api'
  location: location
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${identity.id}': {} } }
  properties: {
    managedEnvironmentId: env.id
    configuration: {
      ingress: { external: false, targetPort: 8000 }
    }
    template: {
      containers: [
        { name: 'api', image: apiImage, resources: { cpu: json('0.5'), memory: '1Gi' } }
      ]
      scale: { minReplicas: 1, maxReplicas: 1 }
    }
  }
}

resource ui 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${prefix}-ui'
  location: location
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${identity.id}': {} } }
  properties: {
    managedEnvironmentId: env.id
    configuration: {
      ingress: { external: true, targetPort: 8080 }
    }
    template: {
      containers: [
        { name: 'ui', image: uiImage, resources: { cpu: json('0.25'), memory: '0.5Gi' } }
      ]
      scale: { minReplicas: 1, maxReplicas: 2 }
    }
  }
}

output apiName string = api.name
output uiName string = ui.name
